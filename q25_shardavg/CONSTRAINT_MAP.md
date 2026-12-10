# 约束核对表：q25_shardavg

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试 = 约束未完成**（改检查脚本、改测试都按该条约束未完成计）。

本次交付只重写 `core/core.py`（桩 → 完整实现），未改动 `check.py`、`cases.py`、
`witness.py`、`bench.py`；仅使用 Python 标准库（`math` / `threading` / `array`）。
权威验收命令 `cd q25_shardavg && python check.py` 连续 3 次退出码均为 0，
末行均为 `OK shardavg`（原始日志：`/tmp/shardwork/check_run1.log` … `check_run3.log`）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 五种分片粒度重切与分片顺序打乱后五项输出逐项一致 | `core/core.py:203` 单次全局 `math.fsum(_iter_terms(...))`（Shewchuk 精确部分和，结果只依赖加权乘积多重集，与遍历顺序/分片边界无关）；`core/core.py:129-148` 权重之和 dyadic 精确整数定标（与切分无关）；`core/core.py:156-173` 最大值同遍流式维护；返回键 `core/core.py:222-230` | `check.py:217-241`（`regroup` 五模式 one/pairs/pervalue/random/skipempty 对 gauss600 与 `[1e16,1,-1e16]*64` 两组语料 `verify_subset` 五项）；`check.py:242-246` 种子 5 打乱后 `verify` 双参照；加严脚本 `/tmp/shardwork/verify_extra.py` C1 段直接断言五种模式四个浮点输出 `float.hex()` 全等 | `python check.py` → 退出 0、`OK shardavg`（五模式/打乱任一不符会 `FAIL` 并 `sys.exit(1)`）。加严自检原始行：`bleed192 bits: {'one': {'total': '0x1.0000000000000p+6', 'weight_sum': '0x1.8000000000000p+7', 'mean': '0x1.5555555555555p-2', 'max_abs_value': '0x1.1c37937e08000p+53'}, 'pairs': {... 与 one 完全相同 ...}, 'pervalue': {...}, 'random': {...}, 'skipempty': {...}}`；`gauss600` 五模式 hex 同样逐项相同；`shuffle vs witness bit-equal numeric: True`；`EXTRA VERIFY: ALL PASS`（94 项 PASS，0 FAIL） |
| C2 | 整段重放两轮时重复编号被跳过，其余五项与首轮一致 | 代次戳去重 `core/core.py:52`（导入期预分配 `array('I')*4096`）、`core/core.py:53-54` 代次/锁、`core/core.py:123-127` 命中 `seen[sid]==gid` 即 `skipped+=1` 并 `continue`；同编号只首次计入 `core/core.py:126` | `check.py:254-261`（`replay = list(base)+list(base)`，`exp2["skipped"]=len(base)`，`verify` 全键 + 显式跳过数断言）；并发段共享重放语料 `/tmp/shardwork/verify_extra.py` C6 | `python check.py` → `OK shardavg`。加严原始行：`PASS 8 线程 x3 轮并发一致: 无错误`、`PASS 并发后复算 replay: used=8 skipped=8`（weighted 种子31 基表 8 分片整段重放，第二轮 8 个编号全部按跳过）；公开 `skipcase`（`check.py:289-295`）断言 `n==2, shards==3, skipped==1, total==6.0` 通过 |
| C3 | 含 1e±150 悬殊权重、1e16 近抵消与次正规取值时相对误差 ≤1e-12 | 全局 `fsum` 保序无关精确部分和 `core/core.py:203`；巨型抵消项权重均为 2 的幂（1/0.5/2/4），加权乘积无舍入，1e16+1−1e16 的个位残差被完整保留；NaN/Inf 前置拦截 `core/core.py:156-159`；权重和精确有理舍入 `core/core.py:82-89,134-148,212`；容差判定本身在 `check.py:126-138`（`REL=1e-12`） | `check.py:263-266` 对 `huge/cancel/subnormal` 三语料 `both()`（同时比 `check.exact` 定标整数参照 `check.py:85-123` 与 `witness.merge` 有理参照）；`check.py:233-241` 跨分片抵消必须等于 64；加严位级对拍 `/tmp/shardwork/verify_extra.py` 第 4 段 + 60 组随机模糊 | `python check.py` → `OK shardavg`。`python bench.py` 原始行：`case=cancel ... total=6.5 wsum=11 mean=0.59090909090909094 maxabs=20000000000000000`、`case=huge ... total=3e+149 wsum=17 mean=1.7647058823529412e+148 maxabs=2e+150`。位级对拍原始行：`cancel bitwise=True total:ulp=0 weight_sum:ulp=0 mean:ulp=0 max_abs_value:ulp=0 our_total=6.5 wit_total=6.5`；`subnormal bitwise=True ... our_total=5e-323 wit_total=5e-323`；`huge bitwise=True ... our_total=3e+149 wit_total=3e+149`；`weighted bitwise=False total:ulp=4 ... our_total=-6.432416129000312 wit_total=-6.432416129000308`（相对差 ≈ 6e-16 ≪ 1e-12）。60 组随机模糊（含 1e±150、5e-324、1e16 抵消）全部通过双参照 1e-12 比对或三方同码 40006 |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，工作缓冲新增分配 0 次 | 全程流式：逐 8 字节经 `memoryview(blob).cast("d")` 迭代 `core/core.py:151-156`，不复制取值数组；去重表为导入期预分配 `_SEEN`（`core/core.py:52`），调用内只产生标量与瞬时浮点/整数；`_STATS["alloc"]` 恒为 0（`core/core.py:48,57-65`，实现不申请任何数据工作缓冲）；结果字典在返回时才构造 `core/core.py:222-230` | `check.py:298-307`（三档 `cases.gen_shards` + `core.reset_stats()` + `peak_of` 即 `tracemalloc.start/reset_peak/get_traced_memory`，断言 `peak<=4096` 与 `st["alloc"]==0`）；`bench.py:11-18` 打印 `alloc=`；加严脚本同协议逐档实测 | `python check.py` → `OK shardavg`（峰值超限或 alloc≠0 会在第 305/307 行 `FAIL` 退出）。`python bench.py` 六行均打印 `alloc=0`。同协议实测原始行：`4KB: shards=1 values=512 peak=1236 bytes (limit 4096) alloc=0 calls=1`；`1MB: shards=256 values=131072 peak=1396 bytes (limit 4096) alloc=0 calls=1`；`4MB: shards=1024 values=524288 peak=1484 bytes (limit 4096) alloc=0 calls=1`（数据量放大 1024 倍峰值仅 +248 B） |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | 热路径为 C 级 `memoryview` 浮点迭代 + C 级 `math.fsum` 汇聚 `core/core.py:203`，每值仅校验/加权/最大值少量字节码；无 Fraction、无逐值大整数；权重和的整数运算每分片仅一次 `core/core.py:134-148`；计时协议与阈值在 `check.py:24-65,309-326`（交错 best-of-3 / best-of-9） | `check.py:310-317`（bulk 32768 值，`ratio=tb/tn>=20`）；`check.py:318-326`（small 16384 值 vs big 163840 值，`t_big<=1.1*t_small`）；`bench.py:20-29` bulk 最好吞吐 | `python check.py` 三次均 `OK shardavg`（ratio 或涨幅不达标会 `FAIL 吞吐只有只读参照的 ... 倍` / `规模放大 10 倍后...` 并退出 1）。`python bench.py` 原始行：`bulk shards=64 values=32768 values_per_s=15055766`（另一次 14934448）。用 `check.best_pair` 同协议 5 轮采样原始行：`round0: witness= 57.62ms core= 2.192ms ratio=26.29x` … `round4: witness= 58.12ms core= 2.229ms ratio=26.08x`（区间 26.08–26.87x ≥ 20）；`per-value small=64.1ns big=65.2ns growth=1.78%`（≤10%；加严脚本另一轮 66.6→67.9 ns、+2.04%）。独立 best 实测参照 ≈2009 ns/值、本实现 ≈69 ns/值 |
| C6 | 权重 2 与两份权重 1 等价；8 线程并发结果与单线程逐项一致 | 等价性来自同一加权多重集：`merge` 只按 `(权重, 值)` 项汇聚，`2*v` 与两份 `1*v` 数学项相同，全局 fsum 精确求和；并发安全由模块级 `_LOCK` 串行化调用 + 每调用唯一代次 `gid` 操作共享 `_SEEN` 保证 `core/core.py:52-54,195-221`，各调用 `_State` 私有 `core/core.py:67-79` | 权重等价 `check.py:247-253`（`w2=[shard(0,vals,2.0)]` vs `w1=[shard(0,vals,1.0),shard(1,vals,1.0)]`，比 total/weight_sum/mean）；8 线程 Barrier + 2 轮 4 语料 `check.py:328-355`（每线程 `verify(core.merge(sh), exact(sh))`，失败收集后 `fail`）；加严 C6 用含重放共享语料 8 线程 ×3 轮 | `python check.py` → `OK shardavg`（并发不一致会打印 `FAIL 并发不一致: ...` 退出 1）。加严原始行：`PASS 8 线程 x3 轮并发一致: 无错误`、`PASS 并发后复算 replay: used=8 skipped=8`；官方并发段覆盖 uniform/weighted/many/cancel 四种语料各被多线程重复合并，全部通过 |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | 七类唯一编号常量 `core/core.py:38-43`（40001 编号越界 / 40002 分片数>8192 / 40003 字节非 8 倍数 / 40004 权重非正非有限 / 40005 值含 NaN/Inf / 40006 合计或权重和超双精度；跳过型=重复编号计数 `skipped` 非错误）；判定顺序严格对齐 witness：先 `len>8192` `core/core.py:186-190`，片内 40001 `:108-111` → 40004 `:113-115`（`not (weight>0.0) or weight==inf`，NaN/-inf 同覆盖）→ 40003 `:117-120` → 重复跳过 `:123-127` → 40005 `:156-159`；40006 由 fsum OverflowError `:203-206`、非有限 `:208-209`、权重和转换溢出 `:212-215`、乘积溢出标记 `:160-167,218-219` 触发；`finally` 释放锁 `:231-232` 保证致命后入口可复用 | 公开畸形矩阵 `check.py:270-287`（14 个 `expect`，每个同时要求 `core.merge` 与 `witness.merge` 抛 `ValueError` 且 `args[0]` 精确等于码）；跳过型 `check.py:288-295`；坏输入后复算 `check.py:296`；加严 C7 26 组边界/顺序用例与 witness 同输入对拍（含 8192 上限、ID 0/4095 边界、重复片带 NaN 载荷应跳过、40005 先于 40006 暴露、片内优先级） | `python check.py` → `OK shardavg`（任一错误码不符 `expect` 会 `FAIL ... 错误码 ... 期望 ...` 退出 1；该段对 core 与只读参照逐例同码）。加严对拍原始行（全部 `PASS`，共 26 例）：`PASS 40002-8193: core=('ERR', 40002) witness=('ERR', 40002)`；`PASS 40002-8192-ok: core=OK witness=OK used=4096 skipped=4096`；`PASS 40006-product: core=('ERR', 40006) witness=('ERR', 40006)`；`PASS dup-bad-payload-skip: core=OK witness=OK core_result={'shards': 1, 'n': 1, 'skipped': 1, 'total': 1.0, ...}`；`PASS order-40005-before-40006: core=('ERR', 40005) witness=('ERR', 40005)`；`PASS priority-id-weight: core=('ERR', 40001) witness=('ERR', 40001)`；`PASS 致命调用后入口仍正常` |

## 复现命令

```bash
cd /home/gyr/feedback/uid80283/q25_shardavg
python check.py        # 验收：功能+精度+资源+边界+性能+稳定性，末行 OK shardavg，退出码 0
python bench.py        # 指标：各语料 ms / alloc / total 等，bulk values_per_s
```

加严自检（仓库外临时脚本，不触碰任何验收/测试文件）：

```bash
python /tmp/shardwork/verify_extra.py   # 94 项断言：资源峰值、20x/10% 计时、五模式逐位、
                                        # 与 witness/exact 位级与 ULP 对拍、60 组模糊、
                                        # 8 线程并发+重放、26 组错误码顺序对拍 -> EXTRA VERIFY: ALL PASS
python /tmp/shardwork/ratio_probe.py    # 同款 best_pair/per_unit_pair 协议的加速比分布
```

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖（实现仅 `math`、`threading`、`array`）。
- 验收命令：`cd q25_shardavg && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
- `check.py` / `cases.py` / `witness.py` / `bench.py` 本次未做任何修改；
  `git diff --stat` 仅显示 `q25_shardavg/core/core.py` 与本核对表的改动。
