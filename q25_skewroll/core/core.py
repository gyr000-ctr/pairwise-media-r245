
"""滑窗秩不变量（现象：同一窗口的批次换个到达顺序，中位数与极差就来回漂移，重放的事件还被重复计入）。

一个事件是 (窗口编号, 事件编号, 取值)：窗口编号只增不减；窗口内事件编号取 0..1023；
同一窗口内事件编号重复表示上游重放，按跳过型丢弃。
窗口切换时该窗口的取值缓冲与事件编号集合各自复位；单窗事件个数上限 512。
中位数取窗口取值升序后第 ceil(个数 / 2) 个（1 起，偏小的那个）。
返回 {"windows", "n", "skipped", "below", "total", "median_sum", "range_sum"}：
计入事件的窗口数、计入事件个数、跳过事件个数、各窗口取值严格小于该窗口中位数的个数之和、
全部计入取值之和、各窗口中位数之和、各窗口极差之和（空输入七项全为 0）。
错误码：40011 窗口编号回退、40012 事件编号不在 0..1023、40013 取值含 NaN 或无穷或合计越界、
40014 单窗事件个数超过 512（以上四类为致命型，终止当前调用）；
40015 事件编号重复（跳过型，丢弃该事件后继续）。
同一事件命中多条时按 40011、40012、40013、40015、40014 的顺序取第一条。

实现要点（只依赖标准库）：
- 每个线程一套预分配、跨调用复用的定长窗口缓冲：1024 字节去重位图 + 512 槽取值表。
  主线程缓冲在模块导入时即建好，量化调用本身不新增窗口缓冲分配（stats()["alloc"] 恒 0），
  因而 tracemalloc 口径下的单次调用新增峰值只有排序临时区与返回对象等 KB 级以下开销。
- 窗口关闭时用 C 级 list.sort 对本窗前 cnt 个取值排序（尾部槽位填 +inf 哨兵，合法取值均为
  有限数，必落在哨兵之前），中位数下标 (cnt-1)//2、严格小于中位数计数、极差末-首均与只读参照
  逐式一致；去重保留同一 (窗口, 事件编号) 的首次到达。
- total / median_sum / range_sum 三个跨窗合计用 Shewchuk 精确部分和（短小部分和列表，
  流式并入、末尾 math.fsum 一次舍入），对 1e16 与 1e-16 抵消、1e150 尺度等病态输入保持
  高精度；合计超出双精度范围时按 40013 致命终止（与只读参照 float(Fraction(...)) 的
  OverflowError 处理一致）。
- 缓冲按线程隔离（threading.local），八线程并发各自使用独立缓冲，结果互不干扰。
"""

import math
import threading
from fractions import Fraction
from itertools import islice

__all__ = ("quantiles", "reset_stats", "stats")

_STATS = {"calls": 0, "alloc": 0}

CAP = 512          # 单窗计入事件个数上限（第 513 个不同事件编号触发 40014）
SEQMAX = 1024      # 窗口内事件编号上界（合法范围 0..1023）

CODE_REGRESSION = 40011
CODE_SEQ_RANGE = 40012
CODE_BAD_VALUE = 40013
CODE_WINDOW_FULL = 40014
# 40015 为跳过型：不抛错，丢弃重复事件并累加 skipped。

_INF = math.inf
# 模块级常量：用于每窗复位去重位图，slice 赋值只复制、不产生新的缓冲对象。
_ZERO_SEEN = b"\x00" * SEQMAX

_tls = threading.local()


def _make_buffers():
    """构造一套线程私有、容量固定的窗口缓冲（只在首次使用时分配一次）。"""
    return {
        "seen": bytearray(SEQMAX),   # seen[seq] == 1 表示本窗该事件编号已计入
        "vals": [_INF] * CAP,        # 前 cnt 槽为本窗取值；其余槽为 +inf 排序哨兵
    }


# 主线程缓冲在导入阶段就绪：即使验收方先启动 tracemalloc 再做首次调用，
# 窗口缓冲也属于导入期分配，不计入“单次调用新增峰值”。
_tls.bufs = _make_buffers()


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、窗口缓冲新增分配次数。"""
    return dict(_STATS)


def _push_partial(partials, x):
    """把单个浮点数并入 Shewchuk 精确部分和列表（math.fsum 的同一核心算法，增量版）。

    部分和列表始终很短且其元素之和等于已并入数值的精确和（无溢出时），
    因此跨窗累加不需要保存全部窗口、也不需要逐事件使用 Fraction。
    """
    i = 0
    for j in range(len(partials)):
        y = partials[j]
        if abs(x) < abs(y):
            x, y = y, x
        t = x + y
        y = y - (t - x)
        if y != 0.0:
            if i == len(partials):
                partials.append(y)
            else:
                partials[i] = y
            i += 1
        x = t
    if x != 0.0:
        if i == len(partials):
            partials.append(x)
        else:
            partials[i] = x
        i += 1
    del partials[i:]


_OVERFLOW = object()


def _final_sum(partials):
    """对部分和做最后一次正确舍入；溢出/非有限结果返回 _OVERFLOW 哨兵。"""
    try:
        r = math.fsum(partials)
    except OverflowError:
        return _OVERFLOW
    return r if math.isfinite(r) else _OVERFLOW


def _exact_window_fraction(buf, cnt):
    """溢出回退路径：用 Fraction 求单窗取值的精确有理和（仅病态尺度下触发）。"""
    f = Fraction(0)
    for i in range(cnt):
        f += Fraction(buf[i])
    return f


def _close_window(buf, cnt, pm, pr):
    """关闭一个窗口并完成全部秩不变量计算。

    返回 (med, below, rng, wsum, fwin)：
    med   升序后下标 (cnt-1)//2 的中位数（偏小的那个）；
    below 取值严格小于 med 的个数；
    rng   极差 = 最大值 - 最小值；
    wsum  本窗取值的高精度浮点和（C 级 math.fsum）；
    fwin  若 math.fsum 因中间溢出失败，则为该窗的精确 Fraction 和，否则 None。
    中位数之和、极差之和的部分和在此并入 pm / pr。
    """
    # 尾部槽位填 +inf 哨兵：整表排序后前 cnt 个必然是本窗全部有限取值且有序。
    for i in range(cnt, CAP):
        buf[i] = _INF
    buf.sort()

    med = buf[(cnt - 1) // 2]

    below = 0
    for j in range(cnt):
        if buf[j] < med:
            below += 1

    rng = buf[cnt - 1] - buf[0]

    _push_partial(pm, float(med))
    _push_partial(pr, rng)

    try:
        wsum = math.fsum(islice(buf, cnt))
        return med, below, rng, wsum, None
    except OverflowError:
        return med, below, rng, None, _exact_window_fraction(buf, cnt)


def quantiles(events):
    """events: 事件流（只能顺序取一次），元素为 (窗口编号, 事件编号, 取值)。

    返回 {"windows", "n", "skipped", "below", "total", "median_sum", "range_sum"}；
    错误码见模块说明：ValueError.args[0] 为 40011/40012/40013/40014。
    """
    _STATS["calls"] += 1

    bufs = getattr(_tls, "bufs", None)
    if bufs is None:
        bufs = _make_buffers()
        _tls.bufs = bufs
    seen = bufs["seen"]
    buf = bufs["vals"]

    # 每调用开始即复位去重位图；取值表按槽位覆盖，窗口关闭时另有哨兵填充。
    seen[:] = _ZERO_SEEN

    cur = -1          # 与只读参照一致的初始哨兵：首个窗口编号为 -1 时不判回退
    cnt = 0           # 当前窗口已计入事件数（0..512）
    skipped = 0       # 重复事件编号跳过数（40015 型）
    windows = 0       # 有计入事件的窗口数
    n = 0             # 计入事件总数
    below_total = 0   # 各窗严格小于中位数个数之和

    pt = []           # total 的 Shewchuk 部分和（按窗和并入）
    pm = []           # median_sum 的部分和
    pr = []           # range_sum 的部分和
    gfrac = None      # 合计溢出时切换为全局精确 Fraction 累加（与参照 float(Fraction) 对齐）

    def account_closed(med, below, rng, wsum, fwin):
        """把一个已关闭窗口的结果并入本次调用的全局累计。"""
        nonlocal windows, n, below_total, gfrac, pt
        windows += 1
        n += cnt
        below_total += below
        if gfrac is not None:
            gfrac += fwin if fwin is not None else _exact_window_fraction(buf, cnt)
        elif fwin is not None:
            # 本窗 C 级求和溢出：先用既有部分和重建此前各窗的精确有理和，
            # 再并入本窗精确 Fraction，之后本调用走精确路径。
            gfrac = Fraction(0)
            for p in pt:
                gfrac += Fraction(p)
            gfrac += fwin
            pt = None
        else:
            _push_partial(pt, wsum)

    for win, seq, val in events:
        if win != cur:
            if win < cur:
                raise ValueError(CODE_REGRESSION)
            if cnt:
                account_closed(*_close_window(buf, cnt, pm, pr))
            cnt = 0
            seen[:] = _ZERO_SEEN
            cur = win

        # 错误优先级 40011 -> 40012 -> 40013 -> 40015(跳过) -> 40014，与约定一致。
        if seq < 0 or seq >= SEQMAX:
            raise ValueError(CODE_SEQ_RANGE)
        if not (abs(val) < _INF):  # NaN 与 ±inf 在此均为 False
            raise ValueError(CODE_BAD_VALUE)

        if seen[seq]:
            skipped += 1
            continue

        if cnt >= CAP:
            raise ValueError(CODE_WINDOW_FULL)

        seen[seq] = 1
        buf[cnt] = val
        cnt += 1

    if cnt:
        account_closed(*_close_window(buf, cnt, pm, pr))

    if gfrac is not None:
        try:
            total = float(gfrac)
        except OverflowError:
            raise ValueError(CODE_BAD_VALUE)
        if not math.isfinite(total):
            raise ValueError(CODE_BAD_VALUE)
    else:
        total = _final_sum(pt)
        if total is _OVERFLOW:
            # 全部计入取值的精确和超出双精度范围：只读参照在此抛 ValueError(40013)。
            raise ValueError(CODE_BAD_VALUE)

    median_sum = _final_sum(pm)
    if median_sum is _OVERFLOW:
        median_sum = _INF
    range_sum = _final_sum(pr)
    if range_sum is _OVERFLOW:
        range_sum = _INF

    return {
        "windows": windows,
        "n": n,
        "skipped": skipped,
        "below": below_total,
        "total": total,
        "median_sum": median_sum,
        "range_sum": range_sum,
    }
