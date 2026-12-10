
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条只读参照同时比对。"""
import gc
import sys
import threading
import time
import tracemalloc

import cases
import core
import witness

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个元素的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak

import math
import struct
import zlib

WIDTH = {0x21: 1, 0x22: 2, 0x24: 4}
MINPAY = 8
MAXPAY = 2048
MAXSEG = 8


def exact(blob):
    """第二条参照：整块按下标推进，逐帧取段长与取值，最后一次精确蒸馏。"""
    i = 0
    L = len(blob)
    n = 0
    skipped = 0
    c = [0, 0, 0]
    segs = 0
    digest = 0
    vals = []
    while i + 4 <= L:
        tg = blob[i]
        w = WIDTH.get(tg)
        if w is None:
            raise ValueError(40001)
        nseg = blob[i + 1]
        if nseg < 1 or nseg > MAXSEG:
            raise ValueError(40002)
        nhdr = 4 + nseg * w
        if i + nhdr > L:
            break
        pay = 0
        zero = False
        p = i + 4
        for _ in range(nseg):
            ln = int.from_bytes(blob[p:p + w], "little")
            p += w
            if ln == 0:
                zero = True
            pay += ln
        if pay < MINPAY or pay > MAXPAY:
            raise ValueError(40004)
        need = nhdr + pay + 4
        if i + need > L:
            break
        if zero:
            skipped += 1
            i += need
            continue
        crc = int.from_bytes(blob[i + need - 4:i + need], "little")
        if zlib.crc32(blob[i + nhdr:i + need - 4]) != crc:
            skipped += 1
        else:
            val = struct.unpack_from("<d", blob, i + nhdr)[0]
            if val != val or math.isinf(val):
                raise ValueError(40006)
            vals.append(val)
            n += 1
            digest ^= crc
            segs += nseg
            if tg == 0x21:
                c[0] += 1
            elif tg == 0x22:
                c[1] += 1
            else:
                c[2] += 1
        i += need
    return {"n": n, "skipped": skipped, "by_tag": c, "segs": segs,
            "crc_xor": digest & 0xFFFFFFFF,
            "value_sum": math.fsum(vals) if vals else 0.0}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("n", "skipped", "segs", "crc_xor"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    if list(got.get("by_tag") or []) != exp["by_tag"]:
        fail("%s by_tag=%r 期望 %r" % (tag, got.get("by_tag"), exp["by_tag"]))
    s = got.get("value_sum")
    try:
        s = float(s)
    except (TypeError, ValueError):
        fail("%s value_sum 不是数值" % tag)
    if abs(s - exp["value_sum"]) > REL * max(abs(exp["value_sum"]), 1e-300):
        fail("%s value_sum=%r 期望 %r" % (tag, s, exp["value_sum"]))


def feed(parts):
    """按片段喂入，并检查片段只被取一次。"""
    pulled = {"n": 0}

    def it():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.parse(it())
    if pulled["n"] > len(parts):
        fail("片段被重复消费")
    return got


def both(blob, parts, tag):
    exp = exact(blob)
    verify(feed(parts), exp, tag + "/整块参照")
    verify(feed(parts), witness.parse(parts), tag + "/只读参照")


def raw_frame(tag, nseg, lens, body, crc=None):
    """按声明拼帧，段长与载荷由调用方给定（用于畸形与截断构造）。"""
    w = WIDTH[tag]
    out = bytes([tag, nseg]) + struct.pack("<H", 0)
    for ln in lens:
        out += int(ln).to_bytes(w, "little")
    out += body
    c = (zlib.crc32(body) & 0xFFFFFFFF) if crc is None else crc
    return out + struct.pack("<I", c)


def main():
    # 一、功能：三种标签族 × 任意切分（整块 / 逐字节 / 两字节 / 随机多组）
    for case in ("t1", "t2", "t3"):
        raw, _ev = cases.stream(case, 7)
        for mode, k in (("whole", 0), ("byte", 0), ("pairs", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            both(raw, cases.split(raw, mode, seed=k, k=k), "%s/%s%d" % (case, mode, k))

    # 二、任意切分等价：短流枚举全部两个切点（落进标签、段数、段长、校验和、载荷中间）
    raw, _ev = cases.stream("tiny", 19)
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(feed([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 三、连续处理：三种标签族交替，状态各自复位
    for case in ("t1", "t3", "t2", "mixed", "numeric"):
        raw, _ev = cases.stream(case, 13)
        verify(feed(cases.split(raw, "whole")), exact(raw), case + "/连续1")
        verify(feed(cases.split(raw, "byte")), exact(raw), case + "/连续2")

    # 四、混排与长帧：整块 / 两字节 / 随机切分
    for case in ("mixed", "wide", "long"):
        raw, _ev = cases.stream(case, 17)
        for mode, k in (("whole", 0), ("pairs", 0), ("random", 7), ("random", 401)):
            both(raw, cases.split(raw, mode, seed=k, k=k), "%s/%s%d" % (case, mode, k))

    # 五、精度：极端尺度、近抵消、次正规
    raw, _ev = cases.stream("numeric", 9)
    for mode, k in (("whole", 0), ("byte", 0), ("random", 4)):
        both(raw, cases.split(raw, mode, seed=k, k=k), "numeric/" + mode)

    # 六、边界与畸形：逐类唯一错误编号；跳过型继续，致命型终止
    bad = [
        (40001, b"\x07" + bytes(12)),
        (40001, b"\x20" + cases.frame(0x21, 0, 1.0, [8])[1:]),
        (40001, b"\x23" + bytes(12)),
        (40002, b"\x21\x00" + bytes(12)),
        (40002, b"\x21\x09" + bytes(48)),
        (40004, raw_frame(0x21, 1, [4], bytes(4))),
        (40004, raw_frame(0x22, 1, [2049], bytes(2049))),
        (40004, raw_frame(0x24, 2, [1024, 1025], bytes(2049))),
        (40006, cases.frame(0x22, 3, float("nan"), [8])),
        (40006, cases.frame(0x24, 3, float("inf"), [8])),
        (40006, cases.frame(0x21, 3, float("-inf"), [8])),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.parse(parts)
                fail("畸形帧 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形帧错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形帧抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))

    good = cases.stream("mixed", 21)[0]
    exp = exact(good)
    # 跳过型：3 帧正常 + 1 帧校验和不符 + 1 帧段长为 0
    mix = (cases.frame(0x21, 1, 3.0, [8]) + cases.frame(0x22, 2, 4.0, [9], crc=7)
           + cases.frame(0x24, 3, 5.0, [3, 5]) + cases.frame(0x21, 4, -0.5, [2, 2, 4])
           + raw_frame(0x22, 2, [0, 8], bytes(8)))
    for mode in ("whole", "byte", "random"):
        parts = cases.split(mix, mode, seed=3, k=6)
        got = feed(parts)
        if got["n"] != 3 or got["skipped"] != 2:
            fail("跳过型处理不对：n=%r skipped=%r" % (got.get("n"), got.get("skipped")))
        if got["segs"] != 1 + 2 + 3:
            fail("跳过型段总数 %r 期望 6" % (got.get("segs"),))
        verify(got, witness.parse(parts), "跳过型/只读参照")
    verify(feed(cases.split(good, "byte")), exp, "坏帧之后复算")

    # 七、尾部截断：任意前缀只丢弃尾部残帧
    raw, _ev = cases.stream("mixed", 23)
    for cut in (0, 1, 2, 7, 11, 12, 19, 23, len(raw) - 1, len(raw)):
        both(raw[:cut], [raw[:cut]], "截断%d" % cut)

    # 八、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与暂存峰值
    base = cases.stream("huge", 5)[0]
    tiers = (("4KB", base[:4096]), ("1MB", (base * 2)[:1 << 20]),
             ("4MB", (base * 8)[:4 << 20]))
    for name, blob in tiers:
        core.reset_stats()
        got, peak = peak_of(lambda: core.parse([blob]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("staging", 0) > MEM_MAX:
            fail("%s 暂存峰值 %d 字节超过 %d" % (name, st["staging"], MEM_MAX))
        if st.get("bytes", 0) != len(blob):
            fail("%s 已消费字节 %r != %d" % (name, st.get("bytes"), len(blob)))
        if st.get("frames", 0) != got["n"]:
            fail("%s 帧计数与自报不一致" % name)

    # 九、性能：与只读参照比吞吐，且规模放大 10 倍后每字节耗时涨幅不超过 10%
    lens8 = [512, 512, 512, 512]
    f8 = b"".join(cases.frame(0x22, i & 0xFF, 0.5, lens8, pad=i) for i in range(24))
    f80 = b"".join(cases.frame(0x22, i & 0xFF, 0.5, lens8, pad=i) for i in range(240))
    exp8 = exact(f8)
    parts8 = [f8]
    tb, tn = best_pair(lambda: witness.parse(parts8), lambda: core.parse(parts8))
    got = core.parse(parts8)
    verify(got, exp8, "性能档")
    verify(got, witness.parse(parts8), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    core.parse([f8])
    core.parse([f80])
    t_small, t_big = per_unit_pair(lambda: core.parse([f8]),
                                   lambda: core.parse([f80]), len(f8), len(f80))
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每字节耗时从 %.2f ns 涨到 %.2f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 十、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("t1", "t2", "t3", "mixed"):
        raw, _ev = cases.stream(case, 41)
        docs.append((raw, exact(raw)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                verify(core.parse(cases.split(raw, "random", seed=k + 1, k=7)), exp,
                       "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for raw, exp in docs:
        verify(core.parse(cases.split(raw, "byte")), exp, "并发后复算")

    # 十一、工具链
    import bench
    bench.main()
    print("OK tagframe")
    sys.exit(0)


if __name__ == "__main__":
    main()
