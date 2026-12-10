
"""标签帧构造（按种子生成；验收侧另有未公开的畸形与截断构造）。

帧布局：标签字节 t 属于 {0x21, 0x22, 0x24}，决定段长前缀的宽度（1/2/4 字节小端）；
随后段数 k（1..8）、来源编号 u16 小端、k 个段长前缀、各段首尾相接的载荷、
载荷的 crc32（u32 小端）。载荷总长取 8..2048，前 8 字节为本机小端双精度取值。
"""
import random
import struct
import zlib

WIDTH = {0x21: 1, 0x22: 2, 0x24: 4}
TAGS = (0x21, 0x22, 0x24)
MINPAY = 8
MAXPAY = 2048
MAXSEG = 8
PUBLIC = ("t1", "t2", "t3", "mixed", "wide", "long", "numeric", "tiny",
          "bulk", "huge", "empty")


def frame(tag, src, value, lens, crc=None, pad=0):
    """按布局拼一帧；crc 给定时覆盖真实校验和（用于畸形构造）。"""
    w = WIDTH[tag]
    total = sum(lens)
    head = struct.pack("<d", float(value))
    body = head + bytes([(pad + j) & 0xFF for j in range(total - 8)])
    out = bytes([tag, len(lens)]) + struct.pack("<H", int(src))
    for ln in lens:
        out += int(ln).to_bytes(w, "little")
    out += body
    c = (zlib.crc32(body) & 0xFFFFFFFF) if crc is None else crc
    return out + struct.pack("<I", c)


def _lens(rnd, total, w=1):
    """把 total 拆成 1..8 段，每段长度都能放进宽度 w 的段长前缀。"""
    maxpart = 255 if w == 1 else 65535
    lo = (total + maxpart - 1) // maxpart
    hi = min(MAXSEG, total)
    k = rnd.randint(lo, hi)
    parts = [1] * k
    left = total - k
    idx = list(range(k))
    while left > 0:
        rnd.shuffle(idx)
        for j in idx:
            if left == 0:
                break
            room = maxpart - parts[j]
            if room <= 0:
                continue
            add = rnd.randint(1, min(room, left))
            parts[j] += add
            left -= add
    return parts


def stream(case="mixed", seed=7):
    """返回 (字节串, 事件列表 [(标签, 来源编号, 取值, 段数), ...])。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", []
    ev = []
    parts = []
    if case == "tiny":
        for i, tag in enumerate(TAGS):
            lens = ([8], [4, 4], [2, 2, 4])[i]
            ev.append((tag, i + 1, 1.5 - i, len(lens)))
            parts.append(frame(tag, i + 1, 1.5 - i, lens, pad=i))
    elif case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300)
        for i, v in enumerate(vals):
            tag = TAGS[i % 3]
            lens = _lens(rnd, 8 + i, WIDTH[tag])
            ev.append((tag, i, v, len(lens)))
            parts.append(frame(tag, i, v, lens, pad=i))
    elif case in ("t1", "t2", "t3"):
        tag = {"t1": 0x21, "t2": 0x22, "t3": 0x24}[case]
        for i in range(40):
            total = rnd.choice((8, 9, 17, 64, 129, 257, 1024))
            lens = _lens(rnd, total, WIDTH[tag])
            v = rnd.gauss(0.0, 1.0)
            ev.append((tag, i & 0xFF, v, len(lens)))
            parts.append(frame(tag, i & 0xFF, v, lens, pad=i))
    elif case == "mixed":
        for i in range(36):
            tag = TAGS[(i * 2 + i // 3) % 3]
            total = rnd.choice((8, 12, 33, 100, 512, 1024))
            lens = _lens(rnd, total, WIDTH[tag])
            v = rnd.uniform(-2.0, 2.0)
            ev.append((tag, (i * 7 + 3) & 0xFF, v, len(lens)))
            parts.append(frame(tag, (i * 7 + 3) & 0xFF, v, lens, pad=i * 5))
    elif case == "wide":
        for i in range(24):
            tag = TAGS[1 + (i % 2)]
            lens = [512, 512, 512, 512]
            v = rnd.uniform(-3.0, 3.0)
            ev.append((tag, i & 0xFF, v, 4))
            parts.append(frame(tag, i & 0xFF, v, lens, pad=i))
    elif case == "long":
        for i in range(64):
            tag = TAGS[i % 3]
            lens = _lens(rnd, 1000 + (i % 24), WIDTH[tag])
            v = rnd.gauss(0.0, 1.0)
            ev.append((tag, i & 0xFF, v, len(lens)))
            parts.append(frame(tag, i & 0xFF, v, lens, pad=i))
    elif case == "bulk":
        for i in range(120):
            lens = [205, 205, 205, 205, 204]
            v = 0.25 + (i % 5)
            ev.append((0x21, i & 0xFF, v, len(lens)))
            parts.append(frame(0x21, i & 0xFF, v, lens, pad=i))
    elif case == "huge":
        for i in range(1024):
            lens = [256, 256]
            v = rnd.gauss(0.0, 1.0)
            ev.append((0x22, i & 0xFF, v, 2))
            parts.append(frame(0x22, i & 0xFF, v, lens, pad=i))
    else:
        raise ValueError(case)
    return b"".join(parts), ev


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表：whole / byte / pairs / random。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
