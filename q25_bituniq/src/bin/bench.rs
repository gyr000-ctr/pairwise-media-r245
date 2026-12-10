use std::time::Instant;

use q25_bituniq::{baseline, measure, scan};

fn bitmap(k: usize, words: usize, scale: f64, mut value: impl FnMut(usize, usize) -> u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(24 + k * words * 8);
    out.extend_from_slice(&(k as u32).to_le_bytes());
    out.extend_from_slice(&(words as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&scale.to_le_bytes());
    for i in 0..k {
        for j in 0..words {
            out.extend_from_slice(&value(i, j).to_le_bytes());
        }
    }
    out
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn main() {
    let k = 4usize;
    let words = 32768usize;
    let mut st = 29u64 | 1;
    let d = bitmap(k, words, 0.25, |_i, _j| xorshift(&mut st));

    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();

    let mut tn = f64::INFINITY;
    let mut peak = 0usize;
    let mut allocs = 0u64;
    let mut rep = base;
    for _ in 0..3 {
        let t0 = Instant::now();
        let (r, mem) = measure(|| scan(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
            rep = r;
        }
        peak = mem.peak;
        allocs = mem.allocs;
    }
    println!(
        "bituniq bytes={} bitmaps={} base_ms={:.3} scan_ms={:.3} ns_per_bit={:.3}",
        d.len(),
        k,
        tb * 1e3,
        tn * 1e3,
        tn * 1e9 / (k * words * 64) as f64
    );
    println!(
        "bituniq ratio={:.2}x peak_extra={} B allocs={} union={} inter={} card_sum={} max_card={} total={:.17e}",
        tb / tn.max(1e-9),
        peak,
        allocs,
        rep.union,
        rep.inter,
        rep.card_sum,
        rep.max_card,
        rep.total
    );
}
