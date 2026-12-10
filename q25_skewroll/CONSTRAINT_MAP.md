# 约束核对表：q25_skewroll

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试 = 约束未完成**（改检查脚本、改测试都按该条约束未完成计）。

实现文件：`core/core.py`（仅 Python 标准库；`core/__init__.py` 以 `from .core import *` 导出
`quantiles / reset_stats / stats`）。验收命令 `cd q25_skewroll && python check.py` 连续 3 次
退出码均为 0、末行均为 `OK skewroll`（原始日志 `/tmp/skew_work/check_rep1..3.log`）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 同一窗口的批次任意排列、事件编号逆序、整段重放两轮后七项逐项一致 | 秩计算全部基于窗口收齐后的排序：`core/core.py:127-159`（`_close_window`：哨兵填充→C 级 `list.sort`→中位数下标 `(cnt-1)//2`→严格小于计数→极差）；流式分窗与窗口关闭 `core/core.py:211-239`；去重保留首次到达 `core/core.py:227-236` | `check.py:186-218`（mixed/seed13 的种子 1/2/3 窗口内 shuffle、事件编号逆序、三段重放并核对 adjusted skipped）；另用任务目录外 `/tmp/skew_work/evidence.py` 复跑同款断言并加 8 个重放排列 | `python check.py` → 退出 0、`OK skewroll`。补充探针原始行：`perm seed=1 bitwise_equal_base=True` / `seed=2 True` / `seed=3 True` / `seq-reverse bitwise_equal_base=True` / `replay skipped=927 expected=927 verify=OK`（含重复载荷的重放流 8 个排列与基准字典 `==` 逐位相同） |
| C2 | 重复事件编号按跳过型丢弃并计数，其余六项不变 | 位图去重 `core/core.py:57-60`（`bytearray(1024)`）、每调用/每窗复位 `core/core.py:178,218`；命中重复 `skipped += 1; continue` `core/core.py:227-229`；跳过先于 40014 上限判定 `core/core.py:231-232`，与约定优先级 40015 在 40014 前一致 | `check.py:206-218`（重放多轮 skipped 断言）、`check.py:246-254`（`(0,0,2.0),(0,1,4.0),(0,0,99.0),...` 的 n=4/skipped=1/windows=2/total=13/below=1/median_sum=5） | `python check.py` → `OK skewroll`（该段断言失败会 `FAIL 跳过型处理不对…` 并退出 1）。探针原始行：`dup result= {'windows': 2, 'n': 4, 'skipped': 1, 'below': 1, 'total': 13.0, 'median_sum': 5.0, 'range_sum': 4.0}` |
| C3 | 满窗 / 稀疏窗 / 单事件窗 / 尺寸混排 / 含重放 / 空输入六类形态与两条参照一致 | 同一 `quantiles` 路径对任意窗尺寸成立：容量常量 `CAP=512/SEQMAX=1024`（`core/core.py:39-40`）；空流时 `pt/pm/pr` 为空、`_final_sum([])=math.fsum([])=0.0`（`core/core.py:110-116,249-268`） | `check.py:178-183`（full/sparse/single/mixed/replay + 空输入，`both()` 同时比对 `exact` 与 `witness`）、`check.py:220-222`（单窗 cnt=1,2,3,511,512 逐档 `both`） | `python bench.py` 原始行（同一份语料，七项与 `witness` 基线一致）：`case=full events=4096 windows=8 skipped=0 below=2040 alloc=0 ... total=36.798989005415109 med=0.077361478569810405 rng=48.546152060288769`；`case=sparse ... windows=40 ... below=70 ...`；`case=single events=120 windows=120 ...`；`case=mixed events=619 windows=6 below=305 ...`；`case=replay events=624 windows=6 skipped=240 below=186 ...`；`python check.py` → `OK skewroll` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，窗口缓冲新增分配 0 次 | 线程私有定长缓冲在 `_make_buffers` 一次分配并跨调用复用（`core/core.py:55-60`）；主线程缓冲导入期建好（`core/core.py:65`）；`reset_stats/stats` 计数器 `_STATS["alloc"]` 恒为 0、调用路径不分配窗口缓冲（`core/core.py:37,68-75`）；调用内仅有短小部分和列表与返回字典，排序临时区为 C 层 512 槽临时指针 | `check.py:257-266`（三档 `cases.gen_events(1/256/1024)`，`tracemalloc` 峰值断言 `peak > 4096` 即 FAIL，`stats()["alloc"] != 0` 即 FAIL）；`bench.py:11-19` 每例打印 `alloc=` | 验收 `python check.py` 通过（含该资源段，否则在打印 bench 前退出）。复用 `check.peak_of` 原样口径的探针原始行：`tier=4KB events=512 peak_bytes=1569 limit=4096 pass=True alloc=0`；`tier=1MB events=131072 peak_bytes=2025 ... alloc=0`；`tier=4MB events=524288 peak_bytes=1825 ... alloc=0`。`python bench.py` 六行均含 `alloc=0` |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每事件耗时上升 ≤10% | 热循环每事件仅：分窗比较、编号范围、有限值判定、位图查写、定长槽写入（`core/core.py:211-236`）；每窗一次 C 级 `list.sort` 与 C 级 `math.fsum`（`core/core.py:141,156`），无逐事件 Fraction、无 O(n²) 扫描 | `check.py:268-287`（`best_pair` 交错 3 轮取最小比 `ACCEL=20.0`；`bulk` 8192 事件；`per_unit_pair` 9 轮比 small=4096 / big=40960 即 10×，`DROP=0.10`） | `python check.py` → `OK skewroll`（倍率/涨幅不达标会分别 `FAIL 吞吐只有只读参照的…倍` / `FAIL 规模放大 10 倍…`）。`python bench.py` 原始行：`bulk events=8192 events_per_s=7975498`（本机最佳约 1.20 ms）。复用 `check.best_pair/per_unit_pair` 的探针原始行：`witness_best=43.6722 ms core_best=1.2068 ms ratio=36.19x required>=20 pass=True`；`per-event small=128.2 ns big=133.2 ns rise=3.92% limit<=10% pass=True` |
| C6 | 病态数值七项与高精度参照差 ≤1e-12；8 线程并发一致 | 跨窗合计用增量 Shewchuk 精确部分和 `_push_partial`（`core/core.py:78-104`）+ 末尾 `math.fsum` 一次舍入（`core/core.py:110-116,249-259`）；`math.fsum` 中间溢出时回退 `Fraction` 精确窗和并切换全局精确累加（`core/core.py:119-124,155-159,200-207,241-247`）；线程缓冲隔离 `threading.local`（`core/core.py:52,65,170-175`） | `check.py:224-230`（numeric 1e±150/次正规/近零抵消，`both` 对 `exact` 与 `witness` 双参照，容差 `REL=1e-12` 见 `check.py:13-16,144-156`）；`check.py:289-316`（Barrier(8)、4 语料、每线程 2 轮、主线程复算） | `python check.py` → `OK skewroll`。探针原始行：`numeric verify(exact+witness)=OK result={'windows': 4, 'n': 40, 'skipped': 0, 'below': 16, 'total': 2e+150, 'median_sum': 2e-323, 'range_sum': 8e+150}`；`subnormal ... median_sum=-5e-324 range_sum=1e-323`；`cancel ... total=1.0 median_sum=1e-16 range_sum=2e+16`；`concurrency errors=[] -> OK`。另测 `[(1e308,-1e308,1e308,-1e308)]` 溢出-抵消：core 与 witness 均 `total=0.0, median_sum=-1e+308, range_sum=inf` 逐值一致 |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | 40011 窗口回退 `core/core.py:212-214`（沿用参照 `cur=-1` 哨兵语义）；40012 编号越界 `core/core.py:222-223`；40013 NaN/无穷/合计越界 `core/core.py:224-225,244-245,250-252`；40014 单窗 >512 `core/core.py:231-232`；40015 重复跳过 `core/core.py:227-229`；判定顺序严格为 40011→40012→40013→40015→40014（`core/core.py:211-236`）；每次调用局部状态全新、TLS 缓冲开头复位，致命异常后下一次调用即可用 | `check.py:232-255`（8 条畸形 `expect()` 同时要求 core 与 witness 抛 `ValueError` 且 `args[0]` 精确相等；跳过型用例后 `both(good,"坏输入之后复算")`） | `python check.py` → `OK skewroll`（错误码不符会 `FAIL 畸形事件…错误码…`）。探针矩阵原始行（core 与 witness 编号逐条一致）：9 条畸形全部 `match=True`，含 `expected=40013 ... [(0,i,1e308) for i in range(400)] ... witness_raised=40013 match=True`；`post-fatal reuse verify=OK`。另测 n=2/100/400/512 个 1e308 合计溢出 core 与 witness 均为 `40013`，溢出后复用调用返回 `{'windows': 1, 'n': 2, ..., 'total': 3.0, ...}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖（实现仅用 `math / threading / fractions / itertools`）。
- 验收命令：`cd q25_skewroll && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 复现记录（本机 Python 3.12.16，Linux x86_64，12 核）

```bash
cd /home/gyr/feedback/uid80284/q25_skewroll
python check.py          # 连续 3 次：CHECK_EXIT=0，末行 "OK skewroll"
python bench.py          # 末两行：bulk events=8192 events_per_s=7975498 / done
```

`python bench.py` 完整原始输出见 `bench_standalone.log`（与 `check.py` 第八节调用 `bench.main()`
的输出一致）；约束探针脚本与日志在任务目录外 `/tmp/skew_work/evidence.py`、
`/tmp/skew_work/evidence.log`（探针直接调用 `check.peak_of / check.best_pair /
check.per_unit_pair / check.verify`，度量口径与验收脚本完全相同）。
