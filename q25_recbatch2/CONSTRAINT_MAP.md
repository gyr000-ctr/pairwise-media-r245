# 约束核对表：q25_recbatch2

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试 = 约束未完成**（改检查脚本、改测试都按该条约束未完成计）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 五种记录边界重切后取值个数与合计一致，记录顺序打乱后六项逐项一致 | `core/core.py` `_fast`：取值区按 `mv[start:end].cast(...)` 精确切片（不错位）；定点走整数 `fixed` 精确累加，双精度第二遍 `_ver3_gen` 对全部计入取值整体 `math.fsum`（正确舍入，与记录边界无关） | `check.py` 第三节「不变量」：`reborder` 五种模式 + `打乱顺序` | `cd q25_recbatch2 && python check.py` → `OK recbatch2`（未触发 `重切/*` 或 `打乱顺序` 失败） |
| C2 | 整段重放两轮时重复记录编号被跳过，其余五项与首轮一致 | `core/core.py` `_fast`：`if stamps[seq] == ep: skipped += 1; continue`（纪元戳去重，同一编号只按首次计入） | `check.py` 第三节「整段重放」 | `python check.py` → `OK recbatch2`；`python bench.py` → `case=replay ... skipped=5 alloc=0` |
| C3 | 三种取值宽度混排与逐条重算一致，相对误差 ≤1e-12 | `core/core.py`：版本 1 `sum(cast("H"))*256`、版本 2 `sum(cast("I"))` 入 `fixed`（2^-16 标尺整数，精确）；版本 3 逐记录 `math.fsum` + 全局 `fsum`，末了一次 `float(Fraction(...))` 舍入；溢出回退 `_exact`（2^-1074 定标整数） | `check.py` 第二节「版本矩阵」、第四节「精度」（cancel/subnormal/huge），与 `exact` 及 `witness` 双参照比对 | `python check.py` → `OK recbatch2`；`python bench.py` → `case=mixed ... by_ver=[8, 8, 8]`、`case=huge`/`cancel`/`subnormal` 不报错 |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，合并缓冲新增分配 0 次 | `core/core.py` `_stamps`：65536 项纪元戳数组线程本地、导入期分配一次（模块末尾 `_stamps()`），调用期零新增分配；`_STATS["alloc"]` 永不自增 | `check.py` 第六节「资源」：`tracemalloc` 峰值 + `core.stats()["alloc"]` | 实测（`tracemalloc`，与 check 同法）：`C4 4KB: 新增峰值 1364 字节, alloc=0`、`C4 1MB: 新增峰值 1556 字节, alloc=0`、`C4 4MB: 新增峰值 1556 字节, alloc=0`；冷启动首次调用 4MB：`峰值 2013 字节, alloc=0` |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | `core/core.py` `_fast`：整段 `memoryview` 零拷贝、`struct.Struct.unpack_from` 解头、C 实现的 `sum`/`math.fsum` 按记录消费取值区 | `check.py` 第七节「性能」：`best_pair` 与 `per_unit_pair`（各取多次最小值） | `python check.py` → `OK recbatch2`；实测：`吞吐倍数 29.52x (参照 32.4 ms / 当前 1.097 ms)`；30 次 `per_unit_pair` 复测：`trials=30 fails=0 median=-0.5% p90=0.3% max=0.6%` |
| C6 | 尾部残记录静默丢弃；8 线程并发结果一致 | `core/core.py` `_fast`：`if end > L: break`（残记录不入任何统计）；纪元戳数组在 `threading.local` 中，无线程间共享可变状态 | `check.py` 第五节「尾部残记录」、第八节「稳定性」（8 线程 barrier 并发） | `python check.py` → `OK recbatch2`；并发压力复测（8 线程 × 200 次 × 7 种语料）：`并发压力: OK` |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | `core/core.py` `_fast`/`_exact`：按 40001→40002→40003→(残记录 break)→40005 跳过→40004 的顺序；`fsum` 中间溢出回退 `_exact`，最终 `float(...)` 溢出 → 40006 | `check.py` 第五节「边界与畸形」：8 条畸形用例 + `expect(40006, ...)` + 跳过型用例 + `坏输入之后复算` | `python check.py` → `OK recbatch2`；另对 300 条随机畸形/截断输入与 `witness` 逐项比对错误码：`error fuzz 300: OK` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。✅（仅 `array`/`math`/`struct`/`threading`/`fractions`/`itertools`）
- 验收命令：`cd q25_recbatch2 && python check.py`（桩必须失败、参考实现必须通过）。✅ 连续 6 次运行全部 `OK recbatch2`
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。✅ 见上表
