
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

CAP = 512
SEQMAX = 1024


def exact(events):
    """第二条参照：按窗口收齐取值与序号，窗口结束时一次排序并精确求和。"""
    cur = -1
    vals = []
    seqs = set()
    windows = 0
    n = 0
    skipped = 0
    below = 0
    sums = []
    meds = []
    ranges = []

    def close():
        if not vals:
            return 0
        cnt = len(vals)
        vals.sort()
        med = vals[(cnt - 1) // 2]
        sums.append(math.fsum(vals))
        meds.append(med)
        ranges.append(vals[-1] - vals[0])
        cnt_below = 0
        for j in range(cnt):
            if vals[j] < med:
                cnt_below += 1
        return (cnt, cnt_below)

    for win, seq, val in events:
        if win != cur:
            if win < cur:
                raise ValueError(40011)
            got = close()
            if got:
                windows += 1
                n += got[0]
                below += got[1]
                vals = []
                seqs = set()
            cur = win
        if seq < 0 or seq >= SEQMAX:
            raise ValueError(40012)
        if val != val or math.isinf(val):
            raise ValueError(40013)
        if seq in seqs:
            skipped += 1
            continue
        if len(vals) >= CAP:
            raise ValueError(40014)
        seqs.add(seq)
        vals.append(val)
    got = close()
    if got:
        windows += 1
        n += got[0]
        below += got[1]
    return {"windows": windows, "n": n, "skipped": skipped, "below": below,
            "total": math.fsum(sums) if sums else 0.0,
            "median_sum": math.fsum(meds) if meds else 0.0,
            "range_sum": math.fsum(ranges) if ranges else 0.0}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("windows", "n", "skipped", "below"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("total", "median_sum", "range_sum"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(ev, tag):
    verify(core.quantiles(iter(ev)), exact(ev), tag + "/逐窗重算")
    verify(core.quantiles(iter(ev)), witness.quantiles(iter(ev)), tag + "/只读参照")


def expect(code, evs, tag):
    for name, fn in (("当前实现", core.quantiles), ("只读参照", witness.quantiles)):
        try:
            fn(iter(evs))
            fail("%s/%s 未报错" % (tag, name))
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("%s/%s 错误码 %r 期望 %d" % (tag, name, e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("%s/%s 抛了 %r 期望 ValueError(%d)" % (tag, name, type(e).__name__, code))


def main():
    # 一、功能：满窗 / 稀疏窗 / 单事件窗 / 尺寸混排 / 含重放
    for case in ("full", "sparse", "single", "mixed", "replay"):
        ev = cases.events(case, 7)
        both(ev, case)
    verify(core.quantiles(iter([])),
           {"windows": 0, "n": 0, "skipped": 0, "below": 0, "total": 0.0,
            "median_sum": 0.0, "range_sum": 0.0}, "空输入")

    # 二、不变量：同一窗口的批次任意排列、整体逆序、重放多轮，统计量不变
    import random
    base = cases.events("mixed", 13)
    exp = exact(base)
    by_win = {}
    for ev in base:
        by_win.setdefault(ev[0], []).append(ev)
    for seed in (1, 2, 3):
        rnd = random.Random(seed)
        perm = []
        for w in sorted(by_win):
            grp = list(by_win[w])
            rnd.shuffle(grp)
            perm.extend(grp)
        verify(core.quantiles(iter(perm)), exp, "窗口内重排%d" % seed)
    rev = []
    for w in sorted(by_win):
        grp = list(by_win[w])
        grp.sort(key=lambda e: -e[1])
        rev.extend(grp)
    verify(core.quantiles(iter(rev)), exp, "事件编号逆序")
    replay = []
    for w in sorted(by_win):
        grp = list(by_win[w])
        replay.extend(grp)
        replay.extend(grp[:len(grp) // 2])
        replay.extend(grp)
    got = core.quantiles(iter(replay))
    exp2 = dict(exp)
    exp2["skipped"] = len(replay) - exp["n"]
    verify(got, exp2, "重放多轮")
    if got["skipped"] != len(replay) - exp["n"]:
        fail("重放多轮的跳过数 %r 期望 %d" % (got.get("skipped"),
                                             len(replay) - exp["n"]))
    # 单窗事件个数从 1 递增到上限：七项逐档一致
    for cnt in (1, 2, 3, 511, CAP):
        ev = [(0, q, float(q) - 3.0) for q in range(cnt)]
        both(ev, "单窗%d" % cnt)

    # 三、精度：极大极小混排、次正规、近零、1e±150 尺度
    ev = cases.events("numeric", 9)
    both(ev, "numeric")
    tiny = [(0, i, 5e-324 if i % 2 else -5e-324) for i in range(64)]
    both(tiny, "次正规")
    cancel = [(0, i, v) for i, v in enumerate((1e16, 1.0, -1e16, 2.0, -2.0, 1e-16))]
    both(cancel, "近零抵消")

    # 四、边界与畸形：逐类唯一错误编号；跳过型继续，致命型终止
    good = cases.events("mixed", 5)
    bad = [
        (40011, [(0, 0, 1.0), (0, 1, 2.0), (-1, 2, 3.0)]),
        (40011, [(3, 0, 1.0), (2, 1, 2.0)]),
        (40012, [(0, SEQMAX, 1.0)]),
        (40012, [(0, -1, 1.0)]),
        (40013, [(0, 0, float("nan"))]),
        (40013, [(0, 0, float("inf"))]),
        (40013, [(0, 0, float("-inf"))]),
        (40014, [(0, i, 1.0) for i in range(CAP + 1)]),
    ]
    for code, evs in bad:
        expect(code, evs, "畸形事件%d" % code)
    # 跳过型：重复事件编号被丢弃并计数，其余不变
    dup = [(0, 0, 2.0), (0, 1, 4.0), (0, 0, 99.0), (0, 2, 6.0), (1, 0, 1.0)]
    got = core.quantiles(iter(dup))
    if got["n"] != 4 or got["skipped"] != 1 or got["windows"] != 2:
        fail("跳过型处理不对：%r" % (got,))
    if abs(got["total"] - 13.0) > 1e-12:
        fail("跳过型合计 %r 期望 13" % (got.get("total"),))
    if got["below"] != 1 or abs(got["median_sum"] - 5.0) > 1e-12:
        fail("跳过型秩统计不对：%r" % (got,))
    both(good, "坏输入之后复算")

    # 五、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与窗口缓冲分配
    for name, nwin in (("4KB", 1), ("1MB", 256), ("4MB", 1024)):
        ev = list(cases.gen_events(nwin))
        core.reset_stats()
        _r, peak = peak_of(lambda: core.quantiles(iter(ev)))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("alloc", 0) != 0:
            fail("%s 窗口缓冲被新增分配了 %d 次" % (name, st["alloc"]))

    # 六、性能：与只读参照比吞吐，且规模放大 10 倍后每事件耗时涨幅不超过 10%
    bulk = cases.events("bulk", 12)
    tb, tn = best_pair(lambda: witness.quantiles(iter(bulk)),
                       lambda: core.quantiles(iter(bulk)))
    got = core.quantiles(iter(bulk))
    verify(got, witness.quantiles(iter(bulk)), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    small = cases.events("bulk", 21, 8)
    big = cases.events("big", 22, 80)
    core.quantiles(iter(small))
    core.quantiles(iter(big))
    t_small, t_big = per_unit_pair(lambda: core.quantiles(iter(small)),
                                   lambda: core.quantiles(iter(big)),
                                   len(small), len(big))
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每事件耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 七、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("full", "sparse", "mixed", "replay"):
        ev = cases.events(case, 31)
        docs.append((ev, exact(ev)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                ev, exp = docs[(k + r) % len(docs)]
                verify(core.quantiles(iter(ev)), exp, "并发%d" % k)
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
    for ev, exp in docs:
        verify(core.quantiles(iter(ev)), exp, "并发后复算")

    # 八、工具链
    import bench
    bench.main()
    print("OK skewroll")
    sys.exit(0)


if __name__ == "__main__":
    main()
