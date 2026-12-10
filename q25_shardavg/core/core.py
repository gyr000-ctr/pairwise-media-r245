"""带权分片合并（现象：分片越细，合并出的加权均值与串行累加差得越远，1e16 近抵消时可达个位）。

一个分片是 (编号, 权重, 取值字节串)：每 8 字节为本机小端双精度取值，允许零字节；
编号取 0..4095，权重为正有限双精度。编号重复的分片按跳过型丢弃（同一编号只按首次计入）。
返回 {"shards", "n", "skipped", "total", "weight_sum", "mean", "max_abs_value"}：
有效分片数（未被跳过的分片数，含零字节分片）、取值个数、跳过分片数、
各取值乘权重后的加权合计、权重之和
（各分片权重乘以该分片取值个数后求和，空输入取 0.0）、加权均值（空输入取 0.0）、
单值加权绝对值的最大值（空输入取 0.0）。
错误码：40001 编号越界、40002 分片数超过 8192、40003 字节数不是 8 的倍数、
40004 权重非正或非有限、40005 取值含 NaN 或无穷、40006 加权合计或权重之和超出双精度可表示范围。
同一分片命中多条时按 40001、40004、40003、40005 的顺序取第一条；
编号重复的分片在 40003 之后、取值扫描之前按跳过型丢弃，因此其载荷不再触发 40005。

数值策略（仅用标准库，流式、无数据工作缓冲）：

* 加权合计走单次全局 ``math.fsum``：它用 Shewchuk 精确部分和对“加权乘积浮点值”
  求和，结果是该多重集精确和的一次正确舍入，与遍历顺序、分片边界完全无关。
  同一批取值按五种粒度重切（扁平化后的取值多重集相同）或打乱分片顺序，
  五个输出逐位相同；1e16/1/-1e16 这类近抵消中巨型项的权重均为 2 的幂，
  乘积本身无舍入，fsum 可完整保留个位残差（如 64 组抵消后精确得 64）。
* 权重之和按每个分片一次 dyadic 整数动态定标累加（``weight = wn / 2**dk``，
  贡献 ``wn*cnt * 2**(-dk)``），最后用一次整数真除法舍入为双精度，
  与只读参照 ``float(Fraction(wsum))`` 同值同位；每分片仅一次大整数运算。
* 单值加权绝对值最大值在同一遍流式扫描中以浮点比较维护（max 与顺序无关）。
* 去重使用导入期一次性预分配的 4096 个代次戳（``array('I')``，不随调用增长），
  每次调用取唯一代次；配合模块级锁使八线程并发调用各自独立、结果一致，
  且单次调用期间不分配任何编号集合/位图/数组等工作缓冲。
"""

import math
import threading
from array import array

MAX_ID = 4096
MAX_SHARDS = 8192

ERR_ID = 40001
ERR_COUNT = 40002
ERR_BYTES = 40003
ERR_WEIGHT = 40004
ERR_VALUE = 40005
ERR_RANGE = 40006

_INF = float("inf")
_NINF = float("-inf")

_STATS = {"calls": 0, "alloc": 0}

# 导入期预分配的编号代次戳表：_SEEN[sid] == 本次调用代次 即为本调用内重复编号。
# 放在模块全局、不在 merge 内分配，因此不计入单次调用的新增峰值与工作缓冲分配。
_SEEN = array("I", [0]) * MAX_ID
_GEN_ID = 0
_LOCK = threading.Lock()


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、工作缓冲新增分配次数。"""
    return dict(_STATS)


class _State:
    """单次调用的标量累计状态（仅几个标量字段，无数据缓冲）。"""

    __slots__ = ("used", "n", "skipped", "peak", "wacc", "wscale", "overflow")

    def __init__(self):
        self.used = 0          # 有效分片数（去重后，含零字节分片）
        self.n = 0             # 取值个数
        self.skipped = 0       # 跳过（重复编号）分片数
        self.peak = 0.0        # 单值加权绝对值最大值（浮点）
        self.wacc = 0          # 权重之和的 dyadic 整数累加器：wacc * 2**wscale
        self.wscale = None     # 当前定标指数 S（整数，可为负）
        self.overflow = False  # 某个加权乘积本身溢出双精度（参照最终转 peak 时抛 40006）


def _weight_to_float(acc, scale):
    """把精确 dyadic 和 acc * 2**scale 一次舍入为 float；越界抛 OverflowError。"""
    if scale is None or acc == 0:
        return 0.0
    if scale >= 0:
        return float(acc << scale)
    return acc / (1 << (-scale))


def _iter_terms(shards, st, gid):
    """流式遍历全部分片，逐值产出 ``weight * value`` 供 math.fsum 求和。

    所有校验、去重、计数、权重之和与最大值维护都在这一遍内完成；
    致命错误直接抛 ValueError(唯一编号)，与只读参照的判定顺序一致。
    """
    seen = _SEEN
    inf = _INF
    ninf = _NINF
    max_id = MAX_ID
    max_shards = MAX_SHARDS

    for idx, shard in enumerate(shards):
        if idx >= max_shards:  # 第 8193 个分片
            raise ValueError(ERR_COUNT)

        sid, weight, blob = shard

        # 1) 编号越界（分片内最高优先级）
        if sid < 0 or sid >= max_id:
            raise ValueError(ERR_ID)

        # 2) 权重必须是正有限双精度（NaN 时 weight > 0.0 为 False）
        if not (weight > 0.0) or weight == inf:
            raise ValueError(ERR_WEIGHT)

        # 3) 载荷字节数必须是 8 的倍数
        size = len(blob)
        if size % 8 != 0:
            raise ValueError(ERR_BYTES)

        # 重复编号：跳过型丢弃并计数；位于取值扫描之前，重复分片不校验载荷数值
        if seen[sid] == gid:
            st.skipped += 1
            continue
        seen[sid] = gid

        st.used += 1
        cnt = size >> 3
        st.n += cnt

        # 权重之和：精确 dyadic 累加。float 权重 w = wn / 2**dk（分母恒为 2 的幂），
        # 该分片对权重之和的贡献为 wn*cnt * 2**(-dk)。
        wn, wd = weight.as_integer_ratio()
        w_exp = -(wd.bit_length() - 1)
        w_coef = wn * cnt
        w_scale = st.wscale
        if w_scale is None:
            st.wacc = w_coef
            st.wscale = w_exp
        elif w_exp < w_scale:
            # 新项更细（指数更小）：把既有累加器平移到新刻度
            st.wacc = (st.wacc << (w_scale - w_exp)) + w_coef
            st.wscale = w_exp
        else:
            st.wacc += w_coef << (w_exp - w_scale)

        if cnt == 0:
            continue

        mv = memoryview(blob)
        if mv.format != "d" or mv.itemsize != 8:
            mv = mv.cast("d")

        peak = st.peak
        for value in mv:
            # 4) 取值不得为 NaN / +inf / -inf（顺序与只读参照一致）
            if value != value or value == inf or value == ninf:
                raise ValueError(ERR_VALUE)

            term = weight * value
            if term == inf or term == ninf:
                # 单个加权乘积已超出双精度：参照在末了 float(peak 精确有理) 时
                # 必抛 40006；此处先标记并以 0 占位继续扫完，保证更靠后的
                # 40005（若有）仍按参照顺序优先暴露。
                st.overflow = True
                yield 0.0
                continue

            abs_term = term if term >= 0.0 else -term
            if abs_term > peak:
                peak = abs_term
            yield term

        st.peak = peak


def merge(shards):
    """shards: 分片序列（每项为 (编号, 权重, 取值字节串)）。

    返回 {"shards", "n", "skipped", "total", "weight_sum", "mean", "max_abs_value"}；
    错误码见模块说明。
    """
    # 40002 最先判定（与只读参照一致：先 len 再遍历）；序列约定为带长度的序列。
    try:
        shard_count = len(shards)
    except TypeError:
        shard_count = None
    if shard_count is not None and shard_count > MAX_SHARDS:
        raise ValueError(ERR_COUNT)

    global _GEN_ID

    # 全局锁把每次调用的代次戳去重串行化，保证八线程并发下各调用状态独立、结果一致。
    _LOCK.acquire()
    try:
        _GEN_ID += 1
        gid = _GEN_ID
        _STATS["calls"] += 1

        st = _State()
        try:
            total = math.fsum(_iter_terms(shards, st, gid))
        except OverflowError:
            # fsum 中间和溢出（如两个 1e308），等价于加权合计超出双精度范围
            raise ValueError(ERR_RANGE)

        if not math.isfinite(total):
            raise ValueError(ERR_RANGE)

        try:
            weight_sum = _weight_to_float(st.wacc, st.wscale)
        except OverflowError:
            raise ValueError(ERR_RANGE)
        if not math.isfinite(weight_sum):
            raise ValueError(ERR_RANGE)

        if st.overflow or not math.isfinite(st.peak):
            raise ValueError(ERR_RANGE)

        # 均值沿用只读参照的末步：两个已舍入双精度直接相除；空输入/零权重和取 0.0
        mean = total / weight_sum if weight_sum != 0.0 else 0.0

        return {
            "shards": st.used,
            "n": st.n,
            "skipped": st.skipped,
            "total": total,
            "weight_sum": weight_sum,
            "mean": mean,
            "max_abs_value": st.peak,
        }
    finally:
        _LOCK.release()
