"""标签帧的流式解析（任意粒度切块、乱序重放均等价）。

帧布局见 cases.py 的模块说明：标签字节、段数、来源编号 u16、1/2/4 字节段长前缀、
各段首尾相接的载荷、载荷校验和 u32。

错误码与优先级（同一帧命中多条时取第一条）：
    40001 标签字节不支持            （致命，终止当前流）
    40002 段数不在 1..8             （致命）
    40004 载荷总长不在 8..2048      （致命）
    40003 段长为 0                  （跳过，丢弃该帧继续）
    40005 载荷校验和不符            （跳过，丢弃该帧继续）
    40006 取值为 NaN 或无穷         （致命）
输入结束时不足一帧的尾部字节直接丢弃，不报错。

内存模型（任意切分下成立）：
- 解析直接在每个输入片段上按下标推进，不复制整个片段，也不拼接大片段；
- 跨切片的至多一个残帧用一个不超过整帧上限（36 + 2048 + 4 = 2088 字节）
  的 bytearray 拼齐；片段末尾未竟的尾部同样只保留 <= 2088 字节的前缀。
- 每次 parse 调用的聚合状态都是局部变量，模块级只有只读常量表与带锁统计计数器，
  因此可被多线程并发调用、可对同一份流反复重放，六项输出逐位相同。
"""

import math
import struct
import threading
import zlib

# 标签字节 -> 段长前缀宽度（小端）
_WIDTH = {0x21: 1, 0x22: 2, 0x24: 4}
_TAG_INDEX = {0x21: 0, 0x22: 1, 0x24: 2}

MINPAY = 8
MAXPAY = 2048
MAXSEG = 8
MAX_FRAME = 4 + MAXSEG * 4 + MAXPAY + 4  # 2088：任何合法/可判定帧的最大长度
_CRC_MASK = 0xFFFFFFFF
_INF = math.inf

# 复用 Struct，避免每帧重复解析格式串
_D_DOUBLE = struct.Struct("<d")
_U32 = struct.Struct("<I")
# 各段长前缀是连续的同宽小端整数，按段数预构建批量解包器
_PREFIX_B = {k: struct.Struct("<%dB" % k) for k in range(1, MAXSEG + 1)}
_PREFIX_H = {k: struct.Struct("<%dH" % k) for k in range(1, MAXSEG + 1)}
_PREFIX_I = {k: struct.Struct("<%dI" % k) for k in range(1, MAXSEG + 1)}

_STATS = {"bytes": 0, "staging": 0, "frames": 0}
_STATS_LOCK = threading.Lock()


def reset_stats():
    """清零模块计数器（已消费字节、暂存峰值、已提交帧数）。"""
    with _STATS_LOCK:
        _STATS["bytes"] = 0
        _STATS["staging"] = 0
        _STATS["frames"] = 0


def stats():
    """返回本模块计数器的副本：已消费字节数、暂存区峰值字节数、已提交帧数。"""
    with _STATS_LOCK:
        return dict(_STATS)


def _decode_prefixes(buf, p, nseg, w):
    """从 buf[p:] 连续读取 nseg 个宽度 w 的小端段长，返回 (总长, 是否含 0)。"""
    if w == 1:
        lens = _PREFIX_B[nseg].unpack_from(buf, p)
    elif w == 2:
        lens = _PREFIX_H[nseg].unpack_from(buf, p)
    else:
        lens = _PREFIX_I[nseg].unpack_from(buf, p)
    pay = 0
    zero = False
    for ln in lens:
        pay += ln
        if ln == 0:
            zero = True
    return pay, zero


def _commit_value(total, comp, val):
    """与只读参照字节码逐运算一致的分支补偿求和，返回 (新 total, 新 comp)。"""
    t = total + val
    if abs(total) >= abs(val):
        comp += (total - t) + val
    else:
        comp += (val - t) + total
    return t, comp


def parse(chunks):
    """解析任意切分的标签帧流。

    chunks: 可迭代的字节片段（任意切分，每片可为空；只顺序消费一遍）。

    返回 {"n", "skipped", "by_tag", "segs", "crc_xor", "value_sum"}：
    已提交帧数、跳过帧数、三种标签（0x21/0x22/0x24）各自帧数（长度 3 的列表）、
    已提交帧的段总数、已提交帧校验和的异或（u32）、已提交取值的补偿求和。

    致命错误抛 ValueError，args[0] 为六类唯一编号之一；跳过型错误只计数并继续。
    """
    n = 0
    skipped = 0
    by_tag = [0, 0, 0]
    segs = 0
    digest = 0
    total = 0.0
    comp = 0.0

    pend = b""        # 上一片末尾、尚不足以成帧的残帧前缀（恒为某帧起始，<= MAX_FRAME）
    bytes_in = 0      # 本次调用从片段迭代器实际取到的字节总数
    staging_peak = 0  # 自有暂存缓冲（残帧 carry / 跨片拼装 acc）峰值

    for chunk in chunks:
        # bytes(bytes) 对 bytes 输入零拷贝；bytearray/memoryview 才复制
        c = chunk if isinstance(chunk, bytes) else bytes(chunk)
        clen = len(c)
        bytes_in += clen
        ci = 0  # 本片内的解析游标（绝对偏移）

        if pend:
            # 上一片残留的是“同一个”未竟帧的前缀；用一个 <= MAX_FRAME 的
            # bytearray 把它与本片开头的必要字节拼齐，避免复制整个大切片。
            acc = bytearray(pend)
            pulled = 0  # 已从 c 取入 acc 的字节数
            waiting = False

            while True:
                la = len(acc)
                if la > staging_peak:
                    staging_peak = la

                if la < 4:
                    take = 4 - la
                    if take > clen - pulled:
                        take = clen - pulled
                    if take > 0:
                        acc.extend(c[pulled:pulled + take])
                        pulled += take
                    if len(acc) < 4:
                        pend = bytes(acc)  # 本片已耗尽，残帧留到下一片
                        waiting = True
                        break
                    continue

                tg = acc[0]
                w = _WIDTH.get(tg)
                if w is None:
                    raise ValueError(40001)
                nseg = acc[1]
                if nseg < 1 or nseg > MAXSEG:
                    raise ValueError(40002)

                nhdr = 4 + nseg * w
                if len(acc) < nhdr:
                    take = nhdr - len(acc)
                    if take > clen - pulled:
                        take = clen - pulled
                    if take > 0:
                        acc.extend(c[pulled:pulled + take])
                        pulled += take
                    if len(acc) < nhdr:
                        pend = bytes(acc)
                        waiting = True
                        break
                    continue

                pay, zero = _decode_prefixes(acc, 4, nseg, w)
                if pay < MINPAY or pay > MAXPAY:
                    raise ValueError(40004)

                need = nhdr + pay + 4
                if len(acc) < need:
                    take = need - len(acc)
                    if take > clen - pulled:
                        take = clen - pulled
                    if take > 0:
                        acc.extend(c[pulled:pulled + take])
                        pulled += take
                    if len(acc) < need:
                        pend = bytes(acc)
                        waiting = True
                        break
                    continue

                # 整帧已完整落在 acc[0:need]，按统一优先级处理
                if zero:
                    skipped += 1
                else:
                    crc = _U32.unpack_from(acc, need - 4)[0]
                    if (zlib.crc32(acc[nhdr:need - 4]) & _CRC_MASK) != crc:
                        skipped += 1  # 40005：校验和不符，丢帧继续
                    else:
                        val = _D_DOUBLE.unpack_from(acc, nhdr)[0]
                        if val != val or val == _INF or val == -_INF:
                            raise ValueError(40006)
                        n += 1
                        digest ^= crc
                        segs += nseg
                        by_tag[_TAG_INDEX[tg]] += 1
                        total, comp = _commit_value(total, comp, val)

                ci = pulled  # 本片中被跨片帧消费掉的前缀长度
                pend = b""
                break

            if waiting:
                continue  # 本片没有更多字节，直接取下一片

        # 直接在本片 c 上从 ci 起按下标排空所有完整帧（热路径，无整块复制）
        i = ci
        while i + 4 <= clen:
            tg = c[i]
            w = _WIDTH.get(tg)
            if w is None:
                raise ValueError(40001)

            nseg = c[i + 1]
            if nseg < 1 or nseg > MAXSEG:
                raise ValueError(40002)

            nhdr = 4 + nseg * w  # 标签 + 段数 + 来源 u16 + nseg 个段长前缀
            if i + nhdr > clen:
                break  # 段长前缀被切片截断：等下一片

            pay, zero = _decode_prefixes(c, i + 4, nseg, w)
            if pay < MINPAY or pay > MAXPAY:
                raise ValueError(40004)

            need = nhdr + pay + 4  # 整帧长度（含尾部 u32 校验和）
            if i + need > clen:
                break  # 载荷或校验和被切片截断：等下一片

            if zero:
                # 40003：段长为 0，跳过该帧（优先级低于 40004，高于 40005/40006）
                skipped += 1
                i += need
                continue

            crc = _U32.unpack_from(c, i + need - 4)[0]
            if (zlib.crc32(c[i + nhdr:i + need - 4]) & _CRC_MASK) != crc:
                # 40005：校验和不符，丢弃该帧继续
                skipped += 1
                i += need
                continue

            val = _D_DOUBLE.unpack_from(c, i + nhdr)[0]
            if val != val or val == _INF or val == -_INF:
                # 40006：NaN / +Inf / -Inf，致命终止
                raise ValueError(40006)

            # 提交一帧
            n += 1
            digest ^= crc
            segs += nseg
            by_tag[_TAG_INDEX[tg]] += 1
            total, comp = _commit_value(total, comp, val)

            i += need

        # 未消费尾部即下一残帧的可用前缀（<= MAX_FRAME）；留到下一片拼接，
        # 所有片段耗尽后仍未竟的尾部在此自然丢弃，不报错。
        pend = c[i:]
        if len(pend) > staging_peak:
            staging_peak = len(pend)

    value_sum = total + comp
    if value_sum != value_sum or value_sum == _INF or value_sum == -_INF:
        raise ValueError(40006)

    with _STATS_LOCK:
        _STATS["bytes"] += bytes_in
        if staging_peak > _STATS["staging"]:
            _STATS["staging"] = staging_peak
        _STATS["frames"] += n

    return {
        "n": n,
        "skipped": skipped,
        "by_tag": by_tag,
        "segs": segs,
        "crc_xor": digest & _CRC_MASK,
        "value_sum": value_sum,
    }
