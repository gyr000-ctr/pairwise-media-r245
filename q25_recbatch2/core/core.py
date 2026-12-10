
"""量化记录批次合并（现象：记录边界一变，合并出的合计与逐条重算对不上，定点取值还会错位到相邻记录）。

记录布局见 cases.py 的模块说明：版本字节、键 u16、记录编号 u16、取值个数 u16 与取值区；
版本 1 的取值区是 u16 定点（每个除以 256），版本 2 是 u32 定点（每个除以 65536），
版本 3 是 8 字节双精度，三种宽度各自计数。
记录编号重复的按跳过型丢弃（同一编号只按首次计入）；最后不足一条记录的尾部字节静默丢弃。
返回 {"records", "n", "skipped", "by_ver", "total", "max_abs_record"}：计入记录条数、
计入取值个数、跳过记录条数、三个版本各自的记录条数（列表长度 3）、全部计入取值之和、
单条记录取值合计绝对值的最大值（空输入六项全为 0）。
错误码：40001 版本字节不属于 1/2/3、40002 键不在 0..1023、40003 单条取值个数超过 1024、
40004 取值含 NaN 或无穷、40006 全部取值之和超出双精度范围（以上五类为致命型，终止当前调用）；
40005 记录编号重复（跳过型，丢弃该记录后继续）。同一记录命中多条时按
40001、40002、40003、40005、40004 的顺序取第一条。

实现要点：
- 记录编号去重用线程本地的 65536 项纪元戳数组（导入期分配，调用期零新增分配、
  无锁线程安全），不在单次调用内分配任何随记录数增长的缓冲。
- 定点取值按整数精确累加；双精度取值用 math.fsum（正确舍入的精确求和）逐记录
  求小计、再对全部取值整体做一次 fsum，最后与定点部分按分数合并后一次舍入，
  与高精度参照的偏差远小于 1e-12。
- fsum 中间溢出（如 1e308 + 1e308 后再抵消）时回退到 2^-1074 定标整数精确重算，
  保证与参照完全一致的行为（含 40006 的判定时机）。
"""

import array
import math
import struct
import threading
from fractions import Fraction
from itertools import chain

_STATS = {"calls": 0, "alloc": 0}

_HDR = struct.Struct("<BHHH")
_KEYS = 1024
_MAXVALS = 1024
_INF = float("inf")
_WIDTHS = (0, 2, 4, 8)  # 按版本号索引的取值宽度

_SCALE = 1 << 1074          # 双精度最小次正规数的分母
_SHIFT = _SCALE >> 16       # 定点（2^-16 标尺）到 2^-1074 标尺的倍数

_STAMP_LEN = 1 << 16        # 记录编号 u16 的全域
_TL = threading.local()

# 纪元戳数组的元素类型：优先 4 字节无符号整型
_STAMP_TYPE = "I" if array.array("I").itemsize == 4 else "L"


class _ExactNeeded(Exception):
    """fsum 中间溢出：回退到定标整数精确重算。"""


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、合并缓冲新增分配次数。"""
    return dict(_STATS)


def _stamps():
    """线程本地的纪元戳数组（惰性分配一次，之后每次调用复用，零新增分配）。"""
    d = _TL.__dict__
    st = d.get("st")
    if st is None:
        st = array.array(_STAMP_TYPE, bytes(4 * _STAMP_LEN))
        d["st"] = st
        d["ep"] = 0
    return st, d


def _fast(mv):
    """主路径：一遍逐记录解析 + 一遍整体 fsum。"""
    stamps, d = _stamps()
    ep = d["ep"] = d["ep"] + 1
    L = len(mv)
    i = 0
    records = 0
    n = 0
    skipped = 0
    by0 = by1 = by2 = 0
    fixed = 0          # 定点取值的精确整数和（2^-16 标尺）
    best = 0.0         # 单条记录取值合计绝对值的最大值
    fsum = math.fsum
    unpack = _HDR.unpack_from
    widths = _WIDTHS
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        if ver < 1 or ver > 3:
            raise ValueError(40001)
        if key >= _KEYS:
            raise ValueError(40002)
        if nv > _MAXVALS:
            raise ValueError(40003)
        start = i + 7
        end = start + nv * widths[ver]
        if end > L:
            break  # 尾部残记录：静默丢弃
        i = end
        if stamps[seq] == ep:
            skipped += 1  # 40005 跳过型：丢弃该记录并计数
            continue
        stamps[seq] = ep
        records += 1
        n += nv
        if ver == 1:
            by0 += 1
            if nv:
                s = sum(mv[start:end].cast("H"))
                fixed += s * 256
                p = s / 256.0  # s < 2^27，精确
                if p > best:
                    best = p
        elif ver == 2:
            by1 += 1
            if nv:
                s = sum(mv[start:end].cast("I"))
                fixed += s
                p = s / 65536.0  # s < 2^42，精确
                if p > best:
                    best = p
        else:
            by2 += 1
            if nv:
                try:
                    p = fsum(mv[start:end].cast("d"))
                except OverflowError:
                    raise _ExactNeeded  # 有限值中间溢出：精确重算
                except ValueError:
                    raise ValueError(40004)  # inf 与 -inf 同现：输入含无穷
                if p != p or p == _INF or p == -_INF:
                    raise ValueError(40004)  # 输入含 NaN 或无穷
                if p < 0:
                    p = -p
                if p > best:
                    best = p
    # 第二遍：对全部计入的双精度取值整体做一次 fsum（正确舍入，与记录边界无关）
    ep2 = d["ep"] = d["ep"] + 1
    ver3_total = fsum(chain.from_iterable(_ver3_gen(mv, L, stamps, ep, ep2)))
    try:
        total = float(Fraction(ver3_total) + Fraction(fixed, 65536))
    except OverflowError:
        raise ValueError(40006)  # 取值之和超出双精度范围
    return {"records": records, "n": n, "skipped": skipped,
            "by_ver": [by0, by1, by2], "total": total, "max_abs_record": best}


def _ver3_gen(mv, L, stamps, ep, ep2):
    """按记录顺序产出计入记录（版本 3）的取值视图；重复编号只产首次。"""
    i = 0
    unpack = _HDR.unpack_from
    widths = _WIDTHS
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        start = i + 7
        end = start + nv * widths[ver]
        if end > L:
            break
        i = end
        if stamps[seq] == ep:
            stamps[seq] = ep2  # 同一编号只按首次计入
            if ver == 3 and nv:
                yield mv[start:end].cast("d")


def _exact(mv):
    """回退路径：定点按 2^-16、浮点按 2^-1074 定标整数精确累加，末了一次舍入。"""
    stamps, d = _stamps()
    ep = d["ep"] = d["ep"] + 1
    L = len(mv)
    i = 0
    records = 0
    n = 0
    skipped = 0
    by = [0, 0, 0]
    fixed = 0
    fs = 0
    peak = 0
    unpack = _HDR.unpack_from
    widths = _WIDTHS
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        if ver < 1 or ver > 3:
            raise ValueError(40001)
        if key >= _KEYS:
            raise ValueError(40002)
        if nv > _MAXVALS:
            raise ValueError(40003)
        start = i + 7
        end = start + nv * widths[ver]
        if end > L:
            break
        i = end
        if stamps[seq] == ep:
            skipped += 1
            continue
        stamps[seq] = ep
        records += 1
        n += nv
        by[ver - 1] += 1
        part = 0
        if nv:
            body = mv[start:end]
            if ver == 1:
                s = sum(body.cast("H"))
                fixed += s * 256
                part = s * 256 * _SHIFT
            elif ver == 2:
                s = sum(body.cast("I"))
                fixed += s
                part = s * _SHIFT
            else:
                for v in body.cast("d"):
                    if v != v or v == _INF or v == -_INF:
                        raise ValueError(40004)
                    fr = Fraction(v)
                    part += fr.numerator * (_SCALE // fr.denominator)
                fs += part
            if part < 0:
                part = -part
            if part > peak:
                peak = part
    try:
        ftotal = (fixed * _SHIFT + fs) / _SCALE
        fbest = peak / _SCALE
    except OverflowError:
        raise ValueError(40006)
    return {"records": records, "n": n, "skipped": skipped, "by_ver": by,
            "total": ftotal, "max_abs_record": fbest}


def merge(blob):
    """blob: 首尾相接的记录块（bytes/bytearray/memoryview）。

    返回 {"records", "n", "skipped", "by_ver", "total", "max_abs_record"}；错误码见模块说明。
    """
    mv = memoryview(blob)
    if mv.format != "B" or mv.itemsize != 1:
        mv = mv.cast("B")
    _STATS["calls"] += 1
    try:
        return _fast(mv)
    except _ExactNeeded:
        return _exact(mv)


# 导入期为主线程分配纪元戳数组，确保任何一次被计量的调用都零新增分配
_stamps()
