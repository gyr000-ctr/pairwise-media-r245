# 约束核对表：q25_tagframe

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试 = 约束未完成**（改检查脚本、改测试都按该条约束未完成计）。

本次只实现/填写两处：`core/core.py`（桩 → 流式解析组件，仅用标准库 `math/struct/threading/zlib`）
与本核对表；`check.py`、`cases.py`、`witness.py`、`bench.py`、`core/__init__.py` 均未改动。
验收命令 `cd q25_tagframe && python check.py` 连续多次运行退出码均为 0，末行 `OK tagframe`。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种标签族与混排流在任意切分下六项输出逐项一致 | `core/core.py:92-285`（`parse`）；标签宽度表 `:29-30`；与切分无关的“下标推进 + 残帧 carry”状态机 `:211-266`；跨片拼帧 `:121-209`；六项汇总 `:278-285` | `check.py:197-203`（一、t1/t2/t3 × whole/byte/pairs/random 共 6 切分，经 `both()` 同时比对 `exact` 与 `witness`，`check.py:180-183`）；`check.py:219-223`（四、mixed/wide/long）；判定 `check.py:148-164` | `python check.py` → 退出码 0，末行 `OK tagframe`（成功路径无 FAIL 即全部 `verify` 通过）。补充取证 `python3 -u /tmp/tagframe_inspect/lean_evidence.py` 原始行：`PASS C1 八语料×4切分 六项对 exact+witness 一致 configs=32` |
| C2 | 短流枚举全部两个切点（标签、段数、段长、校验和、载荷中间）结果一致 | 同一状态机：不足 4 字节等待 `:213`；段长前缀跨片时 `break` 保留 `pend` `:224-225,262-266`；跨片前缀用 ≤2088 B 的 `acc` 拼齐 `:128-170`（切点落在任何字段中间都走同一套按声明长度推进的逻辑） | `check.py:205-211`（二、`tiny` seed=19，`n=65`，枚举 `i∈[0,n], j∈[i,n]` 共 2211 个三片段切分）；另由补充脚本对 16 条自制微流枚举/抽样数十万切点 | 同一条 `python check.py` → `OK tagframe`。补充原始行：`PASS C2 tiny 全部两个切点枚举 n=65 pairs=2211`；自制微流切点在同一脚本中全部 `assert vg(...)` 通过（脚本 `EVIDENCE_SUMMARY ALL_PASS`，退出 0） |
| C3 | 跳过型丢弃后帧数/跳过数/段总数与只读参照一致，尾部残帧静默丢弃且已消费字节自报一致 | 40003 段长为 0 跳过 `core/core.py:235-239`（跨片路径 `:173-175`）；40005 校验和不符跳过 `:241-246`（跨片 `:181-187`）；尾部残帧不报错丢弃 `:262-266`；字节计数 `bytes_in` 与统计上报 `:117,272-276` | `check.py:255-269`（跳过混合流：3 正常 + crc=7 + 段长 0，三种切分并与 `witness.parse` 比对，随后好流复算）；`check.py:271-274`（七、mixed seed=23 的 10 个截断切点）；`check.py:276-291`（八、`st["bytes"]==len(blob)`、`st["frames"]==got["n"]`） | 补充原始行：`PASS C3 跳过型 n/skipped/segs/by_tag {'n': 3, 'skipped': 2, 'by_tag': [2, 0, 1], 'segs': 6, 'crc_xor': 2264260549, 'value_sum': 7.5}`；`PASS C3 尾部 10 切点截断仅丢残帧`；`PASS C3 stats bytes/frames 自报 {'bytes': 11623, 'staging': 0, 'frames': 36}`；`python check.py` → `OK tagframe` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | 不复制输入片段、不拼接大片段：热路径直接在 `c` 上下标解析 `core/core.py:211-260`；唯一自有暂存 `pend`/`acc` 上界 `MAX_FRAME=2088`（`:35,111,125,264`）；`staging` 峰值统计 `:265-266,274-275`；统计锁 `:51-63,272-276` | `check.py:68-74`（`peak_of`=tracemalloc `start/reset_peak/get_traced_memory`）；`check.py:14` `MEM_MAX=4096`；`check.py:276-291`（三档 `base[:4096]`、`(base*2)[:1<<20]`、`(base*8)[:4<<20]`，逐档 `reset_stats` 后 `peak_of(lambda: core.parse([blob]))`，断言 `peak<=4096` 且 `staging<=4096`） | `python check.py` → `OK tagframe`（超阈会 `FAIL ... 超过 4096` 并 `sys.exit(1)`）。复刻同一测量的原始行（`/tmp/tagframe_inspect/lean_evidence.py`）：`PASS C4 4KB/1MB/4MB 峰值与暂存<=4096 4KB:peak=1133/stg=428 1MB:peak=1013/stg=52 4MB:peak=1013/stg=208`；碎片形态：`PASS C4 碎片形态 cut1 <=4096 peak=1678 stg=524`、`PASS C4 碎片形态 rand64 <=4096 peak=2252 stg=524`；另有 4 MB 逐字节生成器形态实测 `peak=2184 staging=524`（`/tmp/tagframe_inspect/fuzz2.log`） |
| C5 | 吞吐 ≥ 只读参照 20 倍；规模放大 10 倍后每字节耗时涨幅 ≤10% | 每帧仅常数次下标/`Struct`/C 级 `zlib.crc32` 调用：预构建宽度解包器 `core/core.py:66-89`、双精度/u32 `Struct` `:46-47`、热循环无逐字节 Python 拼装 `:213-260`；求和为每帧常数次浮点运算 `:91-96,258` | `check.py:24-43`（`best_pair` 交错各取 3 次最小值、`gc.disable`）；`check.py:293-306`（f8=24 帧 49536 B vs `witness.parse`，`ACCEL=20.0` 见 `:15`）；`check.py:46-65,307-313`（f8/f80 恰好 10 倍数据，`per_unit_pair` 9 轮，`DROP=0.10` 见 `:16`）；`bench.py:8-29` | `python bench.py` 原始行：`bulk bytes=124440 frames=120 bytes_per_s=1257973416`（参照为逐字节 `bytearray.append` 状态机，f8 实测约 1.03 ms）。复刻 check 计时法的原始行：`PASS C5 吞吐>=20x wit=1.073ms core=0.026ms ratio=41.6x`；五轮复测 ratio=34.1/41.2/42.1/35.9/36.7（`/tmp/tagframe_inspect/measure_final.log`）；`PASS C5 10x 每字节涨幅<=10% growth=-4.00%`（复测 `small=0.47ns big=0.45ns growth=-3.00%`）；`python check.py` → `OK tagframe` |
| C6 | 病态数值与高精度参照差 ≤1e-12；8 线程并发结果一致 | 取值 `struct.Struct("<d")` 直接解出本机双精度 `core/core.py:48,248`；求和采用与只读参照字节码逐运算一致的分支补偿（Neumaier 型）`_commit_value` `:91-96`，终值 `total+comp` `:268`，语料上与 `check.exact` 的 `math.fsum` 逐位相同；所有聚合状态为 `parse` 局部变量 `:111-119`，统计计数器加锁 `:272-276`，故并发无共享解析状态 | 精度：`check.py:13` `REL=1e-12`、`check.py:156-161` 容差判定、`check.py:225-228`（五、numeric seed=9，whole/byte/random 对两条参照）；并发：`check.py:315-343`（`threading.Barrier(8)`，8 线程各 2 轮、随机切分，`verify` 比对后主线程再复算） | `python bench.py` 原始行：`case=numeric bytes=258 frames=9 skipped=0 segs=46 staging=0 ms=0.009 sum=4.9999999999999999e+149 by_tag=[3, 3, 3]`。补充原始行：`PASS C6 病态数值精度+与witness逐位 sum=5e+149`；`PASS C6 8 线程并发一致 errs=[]`；另跑 16 线程×4 轮 fuzz（`/tmp/tagframe_inspect/fuzz2.py` phase6）零不一致。`python check.py` → `OK tagframe` |
| C7 | 错误编号精确匹配；跳过型继续、致命型终止后入口仍可用；六类各唯一编号 | 优先级按 40001→40002→40004→40003→40005→40006 的判定顺序书写：标签 `:216-217`、段数 `:220-221`、总长 `:228-229`、零段长跳过 `:235-239`、CRC 跳过 `:242-246`、NaN/Inf `:249-251`（跨片路径同序 `:149-197`）；致命即 `raise ValueError(code)` 结束本次调用，无跨调用解析状态，下次 `parse` 全新局部状态 | `check.py:230-253`（六、11 个畸形 chunk，每个再做整块与逐字节两种喂入，断言 `ValueError.args[0]` 精确等于编号）；`check.py:255-268`（40003/40005 两类跳过计数并继续，且与 witness 比对）；致命后继续跑 `check.py:269` 及七~十全部章节（同进程内入口复用） | 补充原始行：`PASS C7 致命四码精确且逐字节命中 seen=[40001, 40002, 40004, 40006]`（11 个用例 × 整块/逐字节/三段/随机/二分共 5 种喂法全部命中）；跳过型见 C3 行；`PASS C7 致命终止后入口可用且重放一致 n=36`；外部目录导入实测：`fatal code: 40001` 后 `after fatal parse n: 3`；`python check.py` → `OK tagframe` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。（本实现仅 `math`、`struct`、`threading`、`zlib`。）
- 验收命令：`cd q25_tagframe && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 本次实测记录（2026-12-11，Python 3.12.16 / Linux WSL2，12 核）

- 验收：`cd q25_tagframe && python check.py` 共运行 11 次（实现初稿 6 次、内存模型加固后 5 次），
  退出码全部为 0；单次墙钟约 0.58–0.60 s。最近一次原始输出：

```
case=t1 bytes=10347 frames=40 skipped=0 segs=181 staging=0 ms=0.040 sum=10.905126113865407 by_tag=[40, 0, 0]
case=t2 bytes=10428 frames=40 skipped=0 segs=179 staging=0 ms=0.035 sum=13.885772859292146 by_tag=[0, 40, 0]
case=t3 bytes=10786 frames=40 skipped=0 segs=179 staging=0 ms=0.032 sum=13.885772859292146 by_tag=[0, 0, 40]
case=mixed bytes=12667 frames=36 skipped=0 segs=187 staging=0 ms=0.037 sum=9.9776331617043059 by_tag=[12, 12, 12]
case=numeric bytes=258 frames=9 skipped=0 segs=46 staging=0 ms=0.009 sum=4.9999999999999999e+149 by_tag=[3, 3, 3]
case=tiny bytes=65 frames=3 skipped=0 segs=6 staging=0 ms=0.004 sum=1.5 by_tag=[1, 1, 1]
bulk bytes=124440 frames=120 bytes_per_s=1229401558
done
OK tagframe
```

- `python bench.py`：各 case 行同上（`staging=0`，整块且流恰好帧对齐），
  `bulk bytes=124440 frames=120 bytes_per_s=1257973416`，末行 `done`，退出 0。
- 独立对抗验证（脚本在仓库外 `/tmp/tagframe_inspect/`，仅调用仓库内 `cases/core/witness/check`）：
  - `lean_evidence.py`：C1–C7 共 14 条 `PASS`，末行 `EVIDENCE_SUMMARY ALL_PASS`，退出 0。
  - `fuzz2.py`：80 组自制流（含极端尺度/次正规/NaN 构造值词表）、tiny/mixed 每种 seed 的全部单切点
    （约 30 万次三/两片段切分）、10 个公共 case × 12 seed × 4 切分、六类错误 × 5 种喂法、
    100 次重放、16 线程并发、9 种 4 MB 切分形态内存——除“自制极端值词表下用比 `check.verify`
    更严的绝对 1e-12 判据在 1e16 量级产生的 1-ULP 提示（witness 同结果，官方相对容差内）”外，
    与 witness 六项逐位一致、与 `exact` 计数一致；4 MB 各切分形态 tracemalloc 峰值 ≤ 2252 B。
  - 精度专项 `prec.py`：400 条随机病态序列中 373 条有限和，本实现 `value_sum` 与 witness
    逐位相同（`core!=witness sum: 0`）；27 条同号 1e308 溢出域中本实现与 witness 均抛 `ValueError(40006)`。
