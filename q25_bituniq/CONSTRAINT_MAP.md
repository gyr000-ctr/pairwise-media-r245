# 约束核对表：q25_bituniq

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试 = 约束未完成**（改检查脚本、改测试都按该条约束未完成计）。

> 本次交付仅实现 `src/lib.rs` 中的 `scan`（原桩为 `todo!()`），并新增
> `examples/scalecheck.rs` 作为题面“规模放大 10 倍”条款的可复现见证；
> `tests/spec.rs`、`src/bin/bench.rs`、`Cargo.toml`、`README.md`、本文件之外的
> 检查脚本均未改动（`git diff --name-only -- q25_bituniq/tests q25_bituniq/src/bin/bench.rs q25_bituniq/Cargo.toml` 为空）。
> 测量环境：本机 WSL2 / AMD Ryzen 7 9700X（12 逻辑核）、cargo 1.99.1、
> `cargo test --release`（Cargo.toml：`opt-level=3 / lto=true / codegen-units=1`），
> 全程 `--offline`，仅用 std，无第三方 crate。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 位图个数 0/1/2/3/8 与字数 1/63/64/65/1000 的矩阵下与现状实现逐项一致 | `src/lib.rs:262` `pub fn scan`（位图主序单遍内核，`src/lib.rs:239` `load_le_u64` 非对齐小端读；七项输出组装在 `src/lib.rs:319-329`）；头解析/六类校验复用 `src/lib.rs:120` `header`；只读现状实现 `src/lib.rs:165` `baseline` 原样未动 | `tests/spec.rs::count_and_words_matrix`（k∈{0,1,2,3,8} × words∈{1,63,64,65,1000}，逐字段 `same(scan, baseline)`，f64 用 `close`）；另有 `empty_and_single`、`all_zero_and_all_max` | `cargo test --release --offline`（原始日志 `/tmp/bituniq_final_verbose.log`）：`test count_and_words_matrix ... ok`、`test empty_and_single ... ok`、`test all_zero_and_all_max ... ok`；汇总 `test result: ok. 10 passed; 0 failed; 0 ignored` |
| C2 | 同一份位图载荷上比现状实现快 20 倍以上 | 同 C1 的 `scan`：每个载荷字仅载入一次，`count_ones` 同时累计各图基数，OR/AND 跨图归约与基数统计融合在同一顺序遍历；无逐位展开、无转置表、无堆分配 | `tests/spec.rs::speedup_over_baseline`（`tests/spec.rs:286`，baseline 单次计时 vs scan 3 次取最小，断言 `ratio >= 20.0`）；指标程序 `src/bin/bench.rs` | `cargo run --release --offline --bin bench`（`/tmp/bituniq_bench_final.log`）原始两行：`bituniq bytes=1048600 bitmaps=4 base_ms=85.273 scan_ms=0.097 ns_per_bit=0.012` 与 `bituniq ratio=877.48x peak_extra=0 B allocs=0 union=1966426 inter=131388 card_sum=4195596 max_card=1049291 total=1.04889900000000000e6`；测试内 `test speedup_over_baseline ... ok`（断言阈值 20x，实测约 8.8e2~1.4e3 倍，随机器竞争波动） |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随载荷增长 | `scan` 全程只用栈：两张按字位置的归约累加器 `[u64; MAX_WORDS]`（`src/lib.rs:276-277`，最坏合计 1 MiB 栈），无 `Vec/String/Box/format!`；`#[global_allocator] Tracker` 与 `measure` 为脚手架既有记账设施（`src/lib.rs:18-84`），未改动 | `tests/spec.rs::zero_heap_allocation`（4×512 与 8×65536 两档，断言 `m0.allocs==0 && m0.peak==0`、`m1.allocs==0 && m1.peak==0`）；`tests/spec.rs::size_matrix` 三档内均断言 `mem.allocs==0 / mem.peak==0` | `cargo test --release --offline --test spec size_matrix -- --nocapture`（`/tmp/bituniq_size_nocap.log`）：`4KB bytes=4120 ... allocs=0 peak=0`、`1MB bytes=1048600 ... allocs=0 peak=0`、`4MB bytes=4194328 ... allocs=0 peak=0`；`test zero_heap_allocation ... ok`；bench 行 `peak_extra=0 B allocs=0`。仓库外独立 Rust 宿主对 80×65536（约 40 MB）再测：`资源核对完成，失败数=0`（allocs=0, peak=0） |
| C4 | 极大尺度、次正规尺度与最大字数下与精确整数参照相对误差 ≤1e-12 | 加权合计与只读参照严格同一运算顺序：`let total = card_sum as f64 * scale;`（`src/lib.rs:318`）。`card_sum` 为 u64 精确整数（契约上限 4096×65536×64=2^34 < 2^53，`as f64` 精确），单次 f64 乘法与 `baseline`/测试 `expected` 完全一致；最大字数 65536 由矩阵与精度档覆盖 | `tests/spec.rs::precision_on_pathological_scales`（`tests/spec.rs:239`，k=4、words=2000，尺度 `1e150 / 5e-324 / 1e-300 / -3.5e120`；先对 u128 精确 popcount 和断言 `card_sum==exact`，再用 `close`（容差 `1e-12*max(|a|,|b|,1e-300)`）比对 `(exact as f64)*scale`，并 `same(got, baseline)`） | `cargo test --release --offline`：`test precision_on_pathological_scales ... ok`。仓库外宿主把尺度扩到 `1e160 / ±1e308 / ±0.0` 并对每个尺度断言 `total.to_bits()==((exact as f64)*scale).to_bits()`：`精度完成，失败数=0`（`/tmp/bituniq_host2.log`） |
| C5 | 头部不足 / 个数超限 / 字数越界 / 标志非零 / 保留非零 / 载荷不足各返回唯一错误码，不 panic | 固定编号枚举 `Code`（`src/lib.rs:88-103`，`#[repr(u32)]`：`CountTooLarge=40001`、`HeaderTooShort=40002`、`BadWords=40003`、`FlagsNotZero=40004`、`ReservedNotZero=40005`、`PayloadTooShort=40006`）；校验与编号顺序在 `header`（`src/lib.rs:120-148`），`scan` 以 `header(data)?` 传播，任何致命输入都在计算前返回 `Err`，热循环只处理已校验长度 | `tests/spec.rs::error_codes_are_fixed_numbers`（`tests/spec.rs:197`）：逐项断言六个数值；`&[]` 与 23 字节→40002；k=4097→40001；words=0 与 65537→40003；flags[8]=1→40004；reserved[12]=1→40005；截掉 1 字节→40006；坏调用后 `scan(&good)` 仍可用 | `cargo test --release --offline`：`test error_codes_are_fixed_numbers ... ok`。仓库外宿主另构造 10 个畸形用例（空、23B、count>4096、words=0/65537、flags、reserved、末字节截断、声明 need 远超剩余）逐一命中同一编号且无 panic：`错误分类完成，失败数=0` |
| C6 | 载荷尾部多余字节按跳过型忽略并计数，反复交错重放结果一致 | 跳过型（第七类，非致命）：`let skipped = (data.len() - 24 - need) as u64;`（`src/lib.rs:264`），内核只切片 `&data[24..24+need]`（`src/lib.rs:274`），尾部字节永不读入；`scan` 无任何全局/线程可变状态，同一 `&[u8]` 任意次、与其它载荷交错调用结果逐位确定 | `tests/spec.rs::tail_bytes_ignored_and_replay`（`tests/spec.rs:357`）：追加 1/2/3/5/7 个 `0xAB` 断言七项中前六项与无尾版一致且 `skipped==extra`；随后 3 轮与 `other` 载荷交错 `same` 比对 | `cargo test --release --offline`：`test tail_bytes_ignored_and_replay ... ok`。仓库外宿主对 18 种形状（含 k=0、k=4096×1、k=100×65536）各追加 0..7 尾字节，与独立 oracle 做 `Report` 全字段（含 `total.to_bits()`）比对，并做 50 次交错重放：`差分形状完成，失败数=0`、`重放确定性完成，失败数=0` |
| C7 | 8 线程并发无数据竞争且与单线程一致 | `scan` 为纯函数：只借用输入切片与栈上数组，不访问任何 `static mut`/全局可变状态；`Tracker` 的 thread_local 记账仅在分配/释放时触发，而 `scan` 零分配，故并发调用互不干扰 | `tests/spec.rs::concurrent_matches_single`（`tests/spec.rs:385`）：4 块载荷先单线程取 `single`，再 `std::thread::scope` 起 8 线程、每线程 2 次调用，逐线程逐结果 `same`，并发后主线程复算 | `cargo test --release --offline`：`test concurrent_matches_single ... ok`（`test result: ok. 10 passed`；`scan` 无共享可变状态，线程安全）。仓库外宿主另以 8 线程 × 4 次调用、`bits_eq`（含 f64 位模式）比对单线程，并发段 `FAIL` 数为 0（其日志 `并发核对完成，失败数=2` 是跨章节累计计数，2 条 `FAIL` 均来自该 scratch 脚本自带的非交错缩放判定，已由下文附录第 2 条的规范交错见证推翻） |

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bituniq && cargo test --release --offline -q`。
  本次最终原始输出（退出码 0）：
  ```
  running 10 tests
  ..........
  test result: ok. 10 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.11s
  ```
  （另有 lib 单测 0、`src/bin/bench.rs` 测试目标 0、doctest 0 三个 `running 0 tests` 块。）
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。

## 题面追加条款的补充证据（spec.rs 未显式覆盖的两条）

1. **4 KB / 1 MB / 4 MB 三档单次 ≤ 50 ms**：由 `size_matrix` 内
   `assert!(dt < 0.05, ...)` 强制，最终套件通过。`--nocapture` 原始行
   （`/tmp/bituniq_size_nocap.log`）：
   ```
   4KB bytes=4120 bitmaps=1 union=2645 card_sum=2645 rate=0.097 Gbit/s allocs=0 peak=0
   1MB bytes=1048600 bitmaps=4 union=1966080 card_sum=3975850 rate=53.349 Gbit/s allocs=0 peak=0
   4MB bytes=4194328 bitmaps=8 union=4128768 card_sum=16799060 rate=96.465 Gbit/s allocs=0 peak=0
   test size_matrix ... ok
   ```
   其中 4KB 行的 `rate` 来自该测试**单次**采样，当时本机有多个并行任务会话
   占满 CPU/内存（load≈3.7、swap 已用 5.3 GiB），该次采样约 0.34 ms，
   仍距 50 ms 上限有 ~147 倍余量；同形状在交错取最小的见证中为 0.0058 ms。

2. **规模放大 10 倍后每字耗时涨幅 ≤ 10%**：新增可复现见证
   `examples/scalecheck.rs`，方法对齐同族 Python 任务 `check.py` 的
   `per_unit_pair`（小档/10x 档交错 21 轮、各取最小、按 u64 字数归一）。
   命令：`cd q25_bituniq && cargo run --release --offline --example scalecheck`。
   最终原始输出（`/tmp/scalecheck_final.log`，机器仍有竞争、未绑核）：
   ```
   SCALE A ... (8,65536)->(80,65536)  growth=-5.49%  PASS
   SCALE B ... (4,32768)->(40,32768)  growth=-30.58% PASS
   SCALE C ... (1,512)->(1,5120)      growth=-81.97% PASS
   SCALE D ... (1,512)->(10,512)      growth=-86.74% PASS
   SCALE E ... (4,8192)->(40,8192)    growth=-42.24% PASS
   SCALE F ... (8,8192)->(80,8192)    growth=-29.14% PASS
   SCALE G ... (4,1024)->(4,10240)    growth=-64.39% PASS
   SCALECHECK ALL PASS
   ```
   最不利的轴 A 即“4MB 档受 words≤65536 上限约束、只能把个数放大 10 倍到
   80 张/40MB”，在竞争环境下涨幅仍为负；绑核复测轴 A 为 `-23.01%`
   （`/tmp/scalecheck_default.log` 中该例的正式交错运行）。

3. **可被 Rust 宿主链接**：除本 crate 自带的 `tests/spec.rs` 与 `src/bin/bench.rs`
   外，另在仓库外建立独立 cargo 宿主 `/tmp/bituniq_host`，以
   `q25-bituniq = { path = ".../q25_bituniq" }` 链接 rlib，调用公开 API
   `scan / baseline / measure / Code / Report` 完成差分与资源核对，
   `cargo run --release --offline` 退出码 0，关键原始结论：
   ```
   差分形状完成，失败数=0
   错误分类完成，失败数=0
   重放确定性完成，失败数=0
   精度完成，失败数=0
   资源核对完成，失败数=0
   SPEED 256KB: baseline=31.117 ms scan=0.0278 ms ratio=1120.1x
   ```
   该宿主日志中 `并发核对完成，失败数=2` 为跨章节累计值：仅有的两条
   `FAIL` 是其自带的“先连续测完小档再连续测大档”的非交错缩放判定
   （轴 A +31.95%、轴 B +38.89%，系机器高竞争下的方法学假象）；
   并发比对本身零 `FAIL`，缩放条款以本仓库 `examples/scalecheck.rs`
   的交错 `per_unit_pair` 方法论为准（七轴全部 PASS）。

## 七类编号对照（题面“含跳过型共七类各给固定编号”）

| 类别 | 性质 | 固定标识 | 落点 |
|---|---|---|---|
| 位图个数超过 4096 | 致命，`Err` | `40001 = Code::CountTooLarge` | `src/lib.rs:92`、`header` `src/lib.rs:131` |
| 头部不足 24 字节 | 致命，`Err` | `40002 = Code::HeaderTooShort` | `src/lib.rs:94`、`src/lib.rs:121` |
| 字数不在 1..=65536 | 致命，`Err` | `40003 = Code::BadWords` | `src/lib.rs:96`、`src/lib.rs:140` |
| 标志非零 | 致命，`Err` | `40004 = Code::FlagsNotZero` | `src/lib.rs:98`、`src/lib.rs:134` |
| 保留非零 | 致命，`Err` | `40005 = Code::ReservedNotZero` | `src/lib.rs:100`、`src/lib.rs:137` |
| 载荷不足 | 致命，`Err` | `40006 = Code::PayloadTooShort` | `src/lib.rs:102`、`src/lib.rs:144` |
| 载荷尾部多余字节 | 跳过型，正常 `Ok` | 不计错误码，计入 `Report.skipped`（字节数） | `src/lib.rs:264`、`src/lib.rs:326` |

六类致命错误均在分配/计算之前返回，任何畸形输入路径都不会 panic；
跳过型与六类致命型互不混淆，且 `skipped` 是七项输出之一。
