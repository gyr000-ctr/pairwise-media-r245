use std::time::Instant;

use q25_bituniq::{baseline, measure, scan, Code, Report, MAX_BITMAPS, MAX_WORDS};

// ---- 造载荷（只给测试与基准脚本用） ----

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

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1e-300)
}

fn same(a: Report, b: Report, tag: &str) {
    assert_eq!(a.bitmaps, b.bitmaps, "{} 位图个数不一致", tag);
    assert_eq!(a.union, b.union, "{} 并集基数不一致", tag);
    assert_eq!(a.inter, b.inter, "{} 交集基数不一致", tag);
    assert_eq!(a.card_sum, b.card_sum, "{} 基数之和不一致", tag);
    assert_eq!(a.max_card, b.max_card, "{} 最大基数不一致", tag);
    assert_eq!(a.skipped, b.skipped, "{} 跳过字节数不一致", tag);
    assert!(close(a.total, b.total), "{} 合计 {} 与 {} 不一致", tag, a.total, b.total);
}

fn head(data: &[u8]) -> (usize, usize, f64) {
    let k = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let words = u32::from_le_bytes([data[4], data[5], data[6], data[7]]) as usize;
    let scale = f64::from_le_bytes([
        data[16], data[17], data[18], data[19], data[20], data[21], data[22], data[23],
    ]);
    (k, words, scale)
}

fn w64(data: &[u8], off: usize) -> u64 {
    u64::from_le_bytes([
        data[off],
        data[off + 1],
        data[off + 2],
        data[off + 3],
        data[off + 4],
        data[off + 5],
        data[off + 6],
        data[off + 7],
    ])
}

/// 测试侧的独立算法：按位位置逐个求并、求交并统计各图基数。
fn expected(data: &[u8]) -> Report {
    let (k, words, scale) = head(data);
    let need = k * words * 8;
    let body = &data[24..24 + need];
    let mut card_sum = 0u64;
    let mut max_card = 0u64;
    for i in 0..k {
        let mut c = 0u64;
        for j in 0..words {
            let mut w = w64(body, (i * words + j) * 8);
            while w != 0 {
                w &= w - 1;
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
    for j in 0..words {
        for b in 0..64u32 {
            let mask = 1u64 << b;
            let mut u = false;
            let mut a = true;
            for i in 0..k {
                let w = w64(body, (i * words + j) * 8);
                if w & mask != 0 {
                    u = true;
                } else {
                    a = false;
                }
            }
            if u {
                union += 1;
            }
            if a && k > 0 {
                inter += 1;
            }
        }
    }
    Report {
        bitmaps: k as u64,
        union,
        inter,
        card_sum,
        max_card,
        skipped: (data.len() - 24 - need) as u64,
        total: (card_sum as f64) * scale,
    }
}

fn code_of(data: &[u8]) -> u32 {
    match scan(data) {
        Err(c) => c as u32,
        Ok(r) => panic!("期望报错，实际返回 {:?}", r),
    }
}

// ---- 一、空载荷与单图 ----

#[test]
fn empty_and_single() {
    let empty = bitmap(0, 8, 2.0, |_i, _j| 0);
    let got = scan(&empty).unwrap();
    assert_eq!(got.bitmaps, 0);
    assert_eq!(got.union, 0);
    assert_eq!(got.inter, 0);
    assert_eq!(got.card_sum, 0);
    assert_eq!(got.max_card, 0);
    assert_eq!(got.total, 0.0);

    let one = bitmap(1, 1, 2.5, |_i, _j| 0b1011);
    let got = scan(&one).unwrap();
    assert_eq!(got.bitmaps, 1);
    assert_eq!(got.union, 3);
    assert_eq!(got.inter, 3);
    assert_eq!(got.card_sum, 3);
    assert_eq!(got.max_card, 3);
    assert!(close(got.total, 7.5), "单图合计 {}", got.total);
    same(got, baseline(&one).unwrap(), "单图");
}

// ---- 二、个数与字数矩阵 ----

#[test]
fn count_and_words_matrix() {
    for k in [0usize, 1, 2, 3, 8] {
        for words in [1usize, 63, 64, 65, 1000] {
            let mut st = (k as u64 * 7919 + words as u64) | 1;
            let d = bitmap(k, words, 0.5, |_i, _j| xorshift(&mut st));
            same(scan(&d).unwrap(), baseline(&d).unwrap(), &format!("个数 {} 字数 {}", k, words));
        }
    }
}

// ---- 三、全零与全满 ----

#[test]
fn all_zero_and_all_max() {
    let zero = bitmap(4, 17, 1.0, |_i, _j| 0);
    let got = scan(&zero).unwrap();
    assert_eq!(got.card_sum, 0);
    assert_eq!(got.union, 0);
    assert_eq!(got.inter, 0);
    assert_eq!(got.max_card, 0);
    same(got, baseline(&zero).unwrap(), "全零");

    let full = bitmap(4, 17, 1.0, |_i, _j| u64::MAX);
    let got = scan(&full).unwrap();
    assert_eq!(got.card_sum, 4 * 17 * 64);
    assert_eq!(got.max_card, 17 * 64);
    assert_eq!(got.union, 17 * 64);
    assert_eq!(got.inter, 17 * 64);
    same(got, baseline(&full).unwrap(), "全满");

    // 交集为空的两张图
    let apart = bitmap(2, 3, 1.0, |i, j| if i == 0 { 1u64 << (j % 64) } else { 2u64 << (j % 64) });
    let got = scan(&apart).unwrap();
    assert_eq!(got.inter, 0);
    assert_eq!(got.union, 6);
    same(got, baseline(&apart).unwrap(), "交集为空");
}

// ---- 四、错误码 ----

#[test]
fn error_codes_are_fixed_numbers() {
    assert_eq!(Code::CountTooLarge as u32, 40001);
    assert_eq!(Code::HeaderTooShort as u32, 40002);
    assert_eq!(Code::BadWords as u32, 40003);
    assert_eq!(Code::FlagsNotZero as u32, 40004);
    assert_eq!(Code::ReservedNotZero as u32, 40005);
    assert_eq!(Code::PayloadTooShort as u32, 40006);

    assert_eq!(code_of(&[]), 40002);
    assert_eq!(code_of(&[0u8; 23]), 40002);

    let good = bitmap(2, 8, 1.0, |i, j| (i * 8 + j) as u64);
    let mut over = good.clone();
    over[0..4].copy_from_slice(&((MAX_BITMAPS as u32) + 1).to_le_bytes());
    assert_eq!(code_of(&over), 40001);

    let mut w0 = good.clone();
    w0[4..8].copy_from_slice(&0u32.to_le_bytes());
    assert_eq!(code_of(&w0), 40003);

    let mut wbig = good.clone();
    wbig[4..8].copy_from_slice(&((MAX_WORDS as u32) + 1).to_le_bytes());
    assert_eq!(code_of(&wbig), 40003);

    let mut flags = good.clone();
    flags[8] = 1;
    assert_eq!(code_of(&flags), 40004);

    let mut res = good.clone();
    res[12] = 1;
    assert_eq!(code_of(&res), 40005);

    let short = &good[..good.len() - 1];
    assert_eq!(code_of(short), 40006);

    // 坏载荷之后同一入口仍可用
    assert_eq!(scan(&good).unwrap().bitmaps, 2);
}

// ---- 五、精度 ----

#[test]
fn precision_on_pathological_scales() {
    let k = 4usize;
    let words = 2000usize;
    let mut st = 12345u64;
    let d = bitmap(k, words, 1.0, |_i, _j| xorshift(&mut st));
    let mut exact: u128 = 0;
    for i in 0..k {
        for j in 0..words {
            exact += w64(&d[24..], (i * words + j) * 8).count_ones() as u128;
        }
    }
    for scale in [1e150f64, 5e-324, 1e-300, -3.5e120] {
        let mut d2 = d.clone();
        d2[16..24].copy_from_slice(&scale.to_le_bytes());
        let got = scan(&d2).unwrap();
        let want = (exact as f64) * scale;
        assert_eq!(got.card_sum as u128, exact, "基数之和与精确整数不一致");
        assert!(
            close(got.total, want),
            "尺度 {} 合计 {} 与精确参照 {} 不一致",
            scale,
            got.total,
            want
        );
        same(got, baseline(&d2).unwrap(), &format!("尺度 {}", scale));
    }
}

// ---- 六、资源：单次调用零堆分配 ----

#[test]
fn zero_heap_allocation() {
    let small = bitmap(4, 512, 1.0, |i, j| (i * 31 + j) as u64);
    let big = bitmap(8, 65536, 1.0, |i, j| (i * 131 + j * 7) as u64);
    let (r0, m0) = measure(|| scan(&small).unwrap());
    assert_eq!(r0.bitmaps, 4);
    assert_eq!(m0.allocs, 0, "小载荷堆分配次数 {} 不是 0", m0.allocs);
    assert_eq!(m0.peak, 0, "小载荷分配峰值 {} 不是 0", m0.peak);
    let (r1, m1) = measure(|| scan(&big).unwrap());
    assert_eq!(r1.bitmaps, 8);
    assert_eq!(m1.allocs, 0, "大载荷堆分配次数 {} 不是 0", m1.allocs);
    assert_eq!(m1.peak, 0, "大载荷分配峰值 {} 不是 0", m1.peak);
}

// ---- 七、吞吐：同一份载荷上比现状实现快 20 倍以上 ----

#[test]
fn speedup_over_baseline() {
    let d = bitmap(4, 8192, 0.25, |i, j| (i as u64 * 2654435761) ^ (j as u64 * 40503));
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    let mut got = Report {
        bitmaps: 0,
        union: 0,
        inter: 0,
        card_sum: 0,
        max_card: 0,
        skipped: 0,
        total: 0.0,
    };
    for _ in 0..3 {
        let t0 = Instant::now();
        got = scan(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
    }
    same(got, base, "性能档");
    assert!(got.card_sum > 1000, "性能档基数太小");
    let ratio = tb / tn.max(1e-9);
    assert!(
        ratio >= 20.0,
        "加速比 {:.2}x 未到 20x（现状 {:.3} ms，当前 {:.3} ms）",
        ratio,
        tb * 1e3,
        tn * 1e3
    );
}

// ---- 八、规模矩阵：约 4 KB / 1 MB / 4 MB 三档 ----

#[test]
fn size_matrix() {
    for (name, k, words) in [
        ("4KB", 1usize, 512usize),
        ("1MB", 4, 32768),
        ("4MB", 8, 65536),
    ] {
        let d = bitmap(k, words, 0.5, |i, j| (i as u64 * 0x9E3779B97F4A7C15) ^ (j as u64 * 3));
        let want = expected(&d);
        let t0 = Instant::now();
        let (rep, mem) = measure(|| scan(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        assert_eq!(rep.bitmaps, k as u64, "{} 档位图个数不对", name);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
        assert!(dt < 0.05, "{} 档单次调用耗时 {:.3} ms 过长", name, dt * 1e3);
        same(rep, want, name);
        println!(
            "{} bytes={} bitmaps={} union={} card_sum={} rate={:.3} Gbit/s allocs={} peak={}",
            name,
            d.len(),
            rep.bitmaps,
            rep.union,
            rep.card_sum,
            (k * words * 64) as f64 / dt / 1e9,
            mem.allocs,
            mem.peak
        );
    }
}

// ---- 九、尾部多余字节与反复交错重放 ----

#[test]
fn tail_bytes_ignored_and_replay() {
    let base = bitmap(3, 5000, 0.75, |i, j| (i as u64 * 37) ^ (j as u64 * 11));
    let want = scan(&base).unwrap();
    for extra in [1usize, 2, 3, 5, 7] {
        let mut d = base.clone();
        d.extend(std::iter::repeat(0xABu8).take(extra));
        let got = scan(&d).unwrap();
        assert_eq!(got.union, want.union, "尾部 {} 字节后并集变了", extra);
        assert_eq!(got.inter, want.inter);
        assert_eq!(got.card_sum, want.card_sum);
        assert_eq!(got.max_card, want.max_card);
        assert!(close(got.total, want.total), "尾部 {} 字节后合计变了", extra);
        assert_eq!(got.skipped, extra as u64, "尾部 {} 字节的跳过计数不对", extra);
    }
    // 反复交错重放：与其它载荷穿插调用后结果不变
    let other = bitmap(2, 321, 1.5, |i, j| (i as u64 + j as u64) & 0xFFFF);
    let mut first = Some(want);
    for _ in 0..3 {
        let _ = scan(&other).unwrap();
        let got = scan(&base).unwrap();
        same(got, first.unwrap(), "交错重放");
        first = Some(got);
    }
}

// ---- 十、并发 ----

#[test]
fn concurrent_matches_single() {
    let blocks: Vec<Vec<u8>> = (0..4u64)
        .map(|k| bitmap(4, 4096, 0.25 + k as f64, |i, j| i as u64 * 7 + j as u64 * k + 1))
        .collect();
    let single: Vec<Report> = blocks.iter().map(|d| scan(d).unwrap()).collect();
    let results: Vec<Vec<Report>> = std::thread::scope(|s| {
        let mut handles = Vec::new();
        for k in 0..8usize {
            let blocks = &blocks;
            handles.push(s.spawn(move || {
                let mut got = Vec::new();
                for r in 0..2 {
                    got.push(scan(&blocks[(k + r) % blocks.len()]).unwrap());
                }
                got
            }));
        }
        handles.into_iter().map(|h| h.join().expect("线程 panic")).collect()
    });
    for (k, got) in results.into_iter().enumerate() {
        for (r, rep) in got.iter().enumerate() {
            same(*rep, single[(k + r) % single.len()], &format!("线程 {}", k));
        }
    }
    for (d, exp) in blocks.iter().zip(single.iter()) {
        same(scan(d).unwrap(), *exp, "并发后复算");
    }
}
