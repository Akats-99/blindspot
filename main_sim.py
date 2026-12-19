"""Chạy mô phỏng offloading và so sánh các chính sách chọn server.

Ví dụ:
    python main_sim.py
    python main_sim.py --vehicles 40 --yolo-ms 150
    python main_sim.py --timings outputs/timings.json     # dùng thời gian YOLO đo thật
"""
import argparse
import csv
import json
from pathlib import Path

from blindspot.edge_sim import POLICIES, SimParams, run_sim


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vehicles", type=int, default=24)
    ap.add_argument("--cloudlets", type=int, default=5)
    ap.add_argument("--cores", type=int, default=2)
    ap.add_argument("--duration", type=float, default=120)
    ap.add_argument("--deadline", type=float, default=3.0)
    ap.add_argument("--yolo-ms", type=float, default=None)
    ap.add_argument("--timings", default=None, help="timings.json do main_video.py tạo ra")
    ap.add_argument("--cache-cap", type=int, default=2, help="số service mỗi cloudlet cache được (1 hoặc 2)")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--outdir", default="outputs")
    a = ap.parse_args()

    p = SimParams(n_vehicles=a.vehicles, n_cloudlets=a.cloudlets, cores=a.cores,
                  duration_s=a.duration, deadline_s=a.deadline, cache_cap=a.cache_cap)
    if a.timings and Path(a.timings).exists():
        t = json.loads(Path(a.timings).read_text())["median_ms"]
        p.yolo_ms = t.get("s2_yolo_ms", p.yolo_ms)
        print(f"Dùng thời gian đo thật: YOLO = {p.yolo_ms} ms")
    if a.yolo_ms:
        p.yolo_ms = a.yolo_ms

    rows, all_lat = [], {}
    for name in POLICIES:
        runs = [run_sim(name, p, seed=s) for s in range(1, a.seeds + 1)]
        avg = lambda k: sum(r[k] for r in runs) / len(runs)
        rows.append({"policy": name, "requests": int(avg("requests")),
                     "mean_s": avg("mean_s"), "p95_s": avg("p95_s"), "p99_s": avg("p99_s"),
                     "deadline_ok_pct": avg("deadline_ok_pct"),
                     "forwarded_pct": avg("forwarded_pct"), "cache_miss_pct": avg("cache_miss_pct")})
        all_lat[name] = runs[0]["lat"]

    print(f"\n{a.vehicles} xe, {a.cloudlets} cloudlet x {a.cores} lõi, hạn chót {a.deadline}s, "
          f"YOLO {p.yolo_ms:.0f} ms, trung bình {a.seeds} lần chạy\n")
    hdr = f"{'chính sách':<14}{'mean(s)':>9}{'p95(s)':>9}{'p99(s)':>9}{'đạt hạn %':>11}{'chuyển %':>10}{'miss cache %':>14}"
    print(hdr); print("-" * len(hdr))
    for r in rows:
        print(f"{r['policy']:<14}{r['mean_s']:>9.3f}{r['p95_s']:>9.3f}{r['p99_s']:>9.3f}"
              f"{r['deadline_ok_pct']:>11.2f}{r['forwarded_pct']:>10.1f}{r['cache_miss_pct']:>14.1f}")

    out = Path(a.outdir); out.mkdir(exist_ok=True)
    with open(out / "sim_results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(7, 4))
        for name, lat in all_lat.items():
            ax.plot(lat, [100 * (i + 1) / len(lat) for i in range(len(lat))], label=name)
        ax.axvline(a.deadline, color="red", ls="--", label=f"hạn {a.deadline}s")
        ax.set_xlabel("Thời gian từ nhận tín hiệu đến cảnh báo (s)"); ax.set_ylabel("% yêu cầu (CDF)")
        ax.set_xscale("log"); ax.grid(alpha=.3); ax.legend()
        fig.tight_layout(); fig.savefig(out / "sim_latency_cdf.png", dpi=150)
        print(f"\nĐã lưu {out/'sim_results.csv'} và {out/'sim_latency_cdf.png'}")
    except ImportError:
        print("\n(Không có matplotlib: bỏ qua biểu đồ)")


if __name__ == "__main__":
    main()
