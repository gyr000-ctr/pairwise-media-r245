//! 规模放大 10 倍的每字耗时稳定性见证（题面追加条款，spec.rs 未覆盖）。
//! 方法对齐同族任务 check.py 的 `per_unit_pair`：小档/10x 档交错 21 轮，
//! 各取最小总耗时，按 `k * words` 个 u64 字归一，涨幅阈值 10%。
//! 运行：`cargo run --release --offline --example scalecheck`。
use std::time::Instant;

use q25_bituniq::scan;

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn build(k: usize, words: usize, seed: u64, scale: f64) -> Vec<u8> {
    let mut st = seed | 1;
    let mut out = Vec::with_capacity(24 + k * words * 8);
    out.extend_from_slice(&(k as u32).to_le_bytes());
    out.extend_from_slice(&(words as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&scale.to_le_bytes());
    for _ in 0..k * words {
        out.extend_from_slice(&xorshift(&mut st).to_le_bytes());
    }
    out
}

/// 交错 reps 轮：每轮先小后大，各取最小总耗时；返回每字纳秒 (small, big) 与最小毫秒。
fn per_unit(
    small: &[u8],
    big: &[u8],
    ks: usize,
    ws: usize,
    kb: usize,
    wb: usize,
    reps: usize,
) -> (f64, f64, f64, f64) {
    let mut best_s = f64::INFINITY;
    let mut best_b = f64::INFINITY;
    for _ in 0..reps {
        let t0 = Instant::now();
        let rs = scan(small).unwrap();
        let ts = t0.elapsed().as_secs_f64();
        let t0 = Instant::now();
        let rb = scan(big).unwrap();
        let tb = t0.elapsed().as_secs_f64();
        std::hint::black_box((rs, rb));
        if ts < best_s {
            best_s = ts;
        }
        if tb < best_b {
            best_b = tb;
        }
    }
    (
        best_s * 1e9 / (ks * ws) as f64,
        best_b * 1e9 / (kb * wb) as f64,
        best_s * 1e3,
        best_b * 1e3,
    )
}

fn main() {
    // 预热
    let w0 = build(2, 64, 1, 1.0);
    for _ in 0..5 {
        let _ = scan(&w0).unwrap();
    }

    let axes: Vec<(&str, (usize, usize), (usize, usize))> = vec![
        (
            "A 4MB tier x10 via k: (8,65536)->(80,65536)",
            (8, 65536),
            (80, 65536),
        ),
        (
            "B 1MB tier x10 via k: (4,32768)->(40,32768)",
            (4, 32768),
            (40, 32768),
        ),
        (
            "C 4KB tier x10 via words: (1,512)->(1,5120)",
            (1, 512),
            (1, 5120),
        ),
        (
            "D 4KB tier x10 via k: (1,512)->(10,512)",
            (1, 512),
            (10, 512),
        ),
        (
            "E perf档 x10 via k: (4,8192)->(40,8192)",
            (4, 8192),
            (40, 8192),
        ),
        (
            "F mid x10 via k: (8,8192)->(80,8192)",
            (8, 8192),
            (80, 8192),
        ),
        ("G words x10: (4,1024)->(4,10240)", (4, 1024), (4, 10240)),
    ];

    let mut all_pass = true;
    for (name, (ks, ws), (kb, wb)) in axes {
        let small = build(ks, ws, 11 + ks as u64 * 7 + ws as u64, 0.5);
        let big = build(kb, wb, 29 + kb as u64 * 7 + wb as u64, 0.5);
        // 单独预热两档
        for _ in 0..3 {
            let _ = scan(&small).unwrap();
            let _ = scan(&big).unwrap();
        }
        let (ps, pb, ms_s, ms_b) = per_unit(&small, &big, ks, ws, kb, wb, 21);
        let growth = pb / ps - 1.0;
        let ok = growth <= 0.10;
        all_pass &= ok;
        println!(
            "SCALE {name}\n   small {ps:.4} ns/word ({ms_s:.4} ms, {} bytes)  big {pb:.4} ns/word ({ms_b:.4} ms, {} bytes)  growth={:+.2}%  {}",
            small.len(), big.len(), growth * 100.0, if ok { "PASS" } else { "FAIL>10%" }
        );
    }
    println!(
        "SCALECHECK {}",
        if all_pass { "ALL PASS" } else { "HAS FAIL" }
    );
    if !all_pass {
        std::process::exit(2);
    }
}
