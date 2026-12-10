//! 位图去重合并：现状实现与待提速的高频调用段入口。
//!
//! 头 24 字节（全部小端）：位图个数 u32、每个位图的字数 u32、标志 u32、保留字段 u32、尺度 f64。
//! 载荷：k 个位图首尾相接，每个位图 words 个 u64 字（小端），位 i*64+b 表示键 i*64+b。
//! 尾部多余字节属于跳过型，忽略并计入 skipped。

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

// ---- 堆分配观测：记录本线程的新增峰值与分配次数 ----

thread_local! {
    static LIVE: Cell<isize> = const { Cell::new(0) };
    static PEAK: Cell<isize> = const { Cell::new(0) };
    static ALLOCS: Cell<u64> = const { Cell::new(0) };
}

pub struct Tracker;

unsafe impl GlobalAlloc for Tracker {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = System.alloc(layout);
        if !p.is_null() {
            count();
            bump(layout.size() as isize);
        }
        p
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout);
        shrink(layout.size() as isize);
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let p = System.realloc(ptr, layout, new_size);
        if !p.is_null() {
            count();
            bump(new_size as isize - layout.size() as isize);
        }
        p
    }
}

fn count() {
    let _ = ALLOCS.try_with(|c| c.set(c.get() + 1));
}

fn bump(d: isize) {
    let _ = LIVE.try_with(|live| {
        let n = live.get() + d;
        live.set(n);
        let _ = PEAK.try_with(|peak| {
            if n > peak.get() {
                peak.set(n);
            }
        });
    });
}

fn shrink(d: isize) {
    let _ = LIVE.try_with(|live| live.set(live.get() - d));
}

#[global_allocator]
static GLOBAL: Tracker = Tracker;

/// 一次调用的分配记账。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mem {
    pub peak: usize,
    pub allocs: u64,
}

/// 在闭包执行期间记录本线程的新增分配峰值与分配次数。
pub fn measure<R>(f: impl FnOnce() -> R) -> (R, Mem) {
    let base = LIVE.with(|c| c.get());
    PEAK.with(|p| p.set(base));
    ALLOCS.with(|c| c.set(0));
    let r = f();
    let peak = PEAK.with(|p| p.get());
    let allocs = ALLOCS.with(|c| c.get());
    (r, Mem { peak: (peak - base).max(0) as usize, allocs })
}

// ---- 错误码 ----

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Code {
    /// 位图个数超过 4096。
    CountTooLarge = 40001,
    /// 头部不足 24 字节。
    HeaderTooShort = 40002,
    /// 每个位图的字数不在 1..=65536。
    BadWords = 40003,
    /// 标志字段非零。
    FlagsNotZero = 40004,
    /// 保留字段非零。
    ReservedNotZero = 40005,
    /// 载荷字节数少于声明所需。
    PayloadTooShort = 40006,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Report {
    pub bitmaps: u64,
    pub union: u64,
    pub inter: u64,
    pub card_sum: u64,
    pub max_card: u64,
    pub skipped: u64,
    pub total: f64,
}

pub const MAX_BITMAPS: usize = 4096;
pub const MAX_WORDS: usize = 65536;
pub const CHUNK: usize = 64;

fn header(data: &[u8]) -> Result<(usize, usize, f64, usize), Code> {
    if data.len() < 24 {
        return Err(Code::HeaderTooShort);
    }
    let k = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let words = u32::from_le_bytes([data[4], data[5], data[6], data[7]]) as usize;
    let flags = u32::from_le_bytes([data[8], data[9], data[10], data[11]]);
    let reserved = u32::from_le_bytes([data[12], data[13], data[14], data[15]]);
    let scale = f64::from_le_bytes([
        data[16], data[17], data[18], data[19], data[20], data[21], data[22], data[23],
    ]);
    if k > MAX_BITMAPS {
        return Err(Code::CountTooLarge);
    }
    if flags != 0 {
        return Err(Code::FlagsNotZero);
    }
    if reserved != 0 {
        return Err(Code::ReservedNotZero);
    }
    if words < 1 || words > MAX_WORDS {
        return Err(Code::BadWords);
    }
    let need = k * words * 8;
    if data.len() - 24 < need {
        return Err(Code::PayloadTooShort);
    }
    Ok((k, words, scale, need))
}

#[inline(always)]
fn word_at(body: &[u8], off: usize) -> u64 {
    u64::from_le_bytes([
        body[off],
        body[off + 1],
        body[off + 2],
        body[off + 3],
        body[off + 4],
        body[off + 5],
        body[off + 6],
        body[off + 7],
    ])
}

/// 现状实现：先把每个位图逐位展开成一张字节表，再按位位置铺一张转置表逐位求并、求交与基数。
pub fn baseline(data: &[u8]) -> Result<Report, Code> {
    let (k, words, scale, need) = header(data)?;
    let body = &data[24..24 + need];
    let bits = words * 64;
    let mut grid: Vec<Vec<u8>> = Vec::with_capacity(k);
    for i in 0..k {
        let mut row: Vec<u8> = Vec::with_capacity(bits);
        for j in 0..words {
            let w = word_at(body, (i * words + j) * 8);
            for b in 0..64 {
                row.push(((w >> b) & 1) as u8);
            }
        }
        grid.push(row);
    }
    let mut card_sum = 0u64;
    let mut max_card = 0u64;
    for row in grid.iter() {
        let mut c = 0u64;
        for x in row.iter() {
            if *x != 0 {
                c += 1;
            }
        }
        card_sum += c;
        if c > max_card {
            max_card = c;
        }
    }
    let mut union = 0u64;
    let mut inter = 0u64;
    if k > 0 {
        // 再按位位置铺一张转置表，逐位置求并、求交
        let mut by_pos: Vec<Vec<u8>> = Vec::with_capacity(bits);
        for pos in 0..bits {
            let mut col: Vec<u8> = Vec::with_capacity(k);
            for row in grid.iter() {
                col.push(row[pos]);
            }
            by_pos.push(col);
        }
        for col in by_pos.iter() {
            let mut u = 0u8;
            let mut a = 1u8;
            for x in col.iter() {
                u |= *x;
                a &= *x;
            }
            if u != 0 {
                union += 1;
            }
            if a != 0 {
                inter += 1;
            }
        }
    }
    Ok(Report {
        bitmaps: k as u64,
        union,
        inter,
        card_sum,
        max_card,
        skipped: (data.len() - 24 - need) as u64,
        total: (card_sum as f64) * scale,
    })
}

// ---- 待实现 ----

/// 从 `body` 的字节偏移 `off` 处非对齐读取一个小端 u64。
///
/// 安全性：调用方（[`scan`]）已通过 [`header`] 的载荷长度校验，
/// 且所有 `off + 8` 都不超过 `body.len()`（恰为 `k * words * 8`）。
#[inline(always)]
fn load_le_u64(body: &[u8], off: usize) -> u64 {
    let p = body.as_ptr();
    // x86_64 为小端，`from_le` 是恒等转换；非对齐读避免逐字节边界检查。
    unsafe { u64::from_le(p.add(off).cast::<u64>().read_unaligned()) }
}

/// 位图去重合并的高频入口。
///
/// 布局：`k` 个位图首尾相接，每个位图占 `words` 个 u64 字，
/// 位图 `i` 的第 `j` 个字位于字节偏移 `(i * words + j) * 8`（位图主序）。
///
/// 算法按位图外层、字位置内层做**单遍顺序扫描**：载荷在内存中只有一条
/// 顺序读流，硬件预取与 TLB 行为不随位图个数或规模放大而退化，因此
/// 规模放大 10 倍后每字耗时保持平稳。并集/交集需要按字位置跨图归约，
/// 故在栈上放置两张长度至多 `MAX_WORDS` 的累加器（各 512 KiB，合计 1 MiB）：
/// 第 0 张图直接播种，其余图顺序做 OR / AND；每张图的基数在同一遍扫描中
/// 用 `count_ones` 累计并更新最大值；最后对两张累加器逐字求位计数得到
/// 并集/交集基数。全程只使用栈，不发生任何堆分配，且无共享可变状态，
/// 可被多线程并发调用，同一输入的输出逐位确定。
///
/// 错误分类与编号完全沿用 [`header`] / [`Code`]：
/// 40001 个数超限、40002 头不足、40003 字数越界、40004 标志非零、
/// 40005 保留非零、40006 载荷不足；尾部多余字节为跳过型，计入 `skipped`。
pub fn scan(data: &[u8]) -> Result<Report, Code> {
    let (k, words, scale, need) = header(data)?;
    let skipped = (data.len() - 24 - need) as u64;

    let mut card_sum = 0u64;
    let mut max_card = 0u64;
    let mut union = 0u64;
    let mut inter = 0u64;

    if k != 0 {
        let body = &data[24..24 + need];

        // 按字位置的跨图归约累加器，全部驻留栈（最坏 2 * 65536 * 8 = 1 MiB），
        // 不经过全局分配器，因此堆分配次数与新增峰值均为 0。
        let mut acc_union = [0u64; MAX_WORDS];
        let mut acc_inter = [0u64; MAX_WORDS];

        // 第 0 张位图：顺序读取并播种两张累加器，同时得到该图基数。
        let mut card0 = 0u64;
        let mut off = 0usize; // 位图 0 紧接头后，段起点即 body 起点
        for j in 0..words {
            let w = load_le_u64(body, off);
            acc_union[j] = w;
            acc_inter[j] = w;
            card0 += w.count_ones() as u64;
            off += 8;
        }
        card_sum = card0;
        max_card = card0;

        // 其余各图：同一条顺序流上做 OR / AND 归约，并逐图统计基数与最大值。
        for i in 1..k {
            let mut card_i = 0u64;
            let mut off = i * words * 8;
            for j in 0..words {
                let w = load_le_u64(body, off);
                acc_union[j] |= w;
                acc_inter[j] &= w;
                card_i += w.count_ones() as u64;
                off += 8;
            }
            card_sum += card_i;
            if card_i > max_card {
                max_card = card_i;
            }
        }

        // 每个字位置的归约结果中，置位位数即该字对并/交基数的贡献。
        for j in 0..words {
            union += acc_union[j].count_ones() as u64;
            inter += acc_inter[j].count_ones() as u64;
        }
    }

    // 与只读参照 baseline / 测试 expected 保持同一运算顺序：
    // 先得到精确整数基数之和（u64 对本契约最大规模仍精确），再乘尺度。
    let total = card_sum as f64 * scale;

    Ok(Report {
        bitmaps: k as u64,
        union,
        inter,
        card_sum,
        max_card,
        skipped,
        total,
    })
}
