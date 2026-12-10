
import time

import cases
import core


def main():
    for case in ("uniform", "weighted", "many", "ragged", "cancel", "huge"):
        sh, n = cases.shards(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.merge(sh)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s shards=%d values=%d skipped=%d alloc=%d ms=%.3f "
              "total=%.17g wsum=%.17g mean=%.17g maxabs=%.17g"
              % (case, len(sh), n, got["skipped"], st["alloc"], dt, got["total"],
                 got["weight_sum"], got["mean"], got["max_abs_value"]))
    sh, n = cases.shards("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.merge(sh)
        dt = time.perf_counter() - t0
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk shards=%d values=%d values_per_s=%.0f" % (len(sh), n, best))
    print("done")


if __name__ == "__main__":
    main()
