"""Huấn luyện agent Double Dueling DQN chọn RSU, rồi so sánh với các chính sách heuristic.

    python train_dqn.py                    # mặc định ~60 episode (vài phút trên CPU)
    python train_dqn.py --episodes 120
Kết quả: models/dqn_offload.pt  và  outputs/dqn_eval.json
"""
import argparse
import json
import random
import time
from pathlib import Path

import numpy as np
import torch

from blindspot.dqn import DEFAULT_WEIGHTS, DQNAgent, DQNPolicy, TrainingPolicy
from blindspot.rsu_env import HEURISTICS, EnvParams, RSUEnv

torch.set_num_threads(2)


def random_params(rng):
    return EnvParams(n_vehicles=rng.choice([15, 25, 35, 45, 60]), speed_kmh=rng.choice([20, 40, 50, 60, 80]),
                     rsu_spacing=rng.choice([200, 300, 400, 500]), cores=rng.choice([1, 2, 2, 3]),
                     cache_cap=rng.choice([1, 2, 2]), yolo_ms=rng.choice([60, 90, 120, 150]),
                     cloud_enabled=rng.random() < 0.8, wan_ms=rng.choice([30, 60, 100]))


def evaluate(policy_factory, params, seeds, sim_s=40.0):
    lat, ok, tot = [], 0, 0
    for sd in seeds:
        env = RSUEnv(params, seed=sd, policy=policy_factory())
        for _ in range(int(sim_s / params.dt)):
            env.step()
        rec = [r for r in env.recent if not r[2]]
        lat += [r[0] for r in rec]
        ok += sum(r[1] for r in rec)
        tot += len(rec)
    lat = np.array(lat)
    return {"mean_s": float(lat.mean()), "p95_s": float(np.percentile(lat, 95)),
            "ok_pct": 100.0 * ok / tot, "frames": int(tot)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=60)
    ap.add_argument("--sim-seconds", type=float, default=40.0)
    ap.add_argument("--out", default=str(DEFAULT_WEIGHTS))
    ap.add_argument("--gamma", type=float, default=0.9)
    ap.add_argument("--report", default="outputs/dqn_eval.json")
    a = ap.parse_args()

    rng = random.Random(0)
    agent = DQNAgent(gamma=a.gamma)
    t0 = time.time()
    for ep in range(a.episodes):
        eps = max(0.05, 1.0 - ep / (0.6 * a.episodes))
        p = random_params(rng)
        pol = TrainingPolicy(agent, eps=eps)
        env = RSUEnv(p, seed=1000 + ep, policy=pol)
        for _ in range(int(a.sim_seconds / p.dt)):
            env.step()
        k = env.kpis()
        if ep % 5 == 0 or ep == a.episodes - 1:
            print(f"ep {ep:3d} eps={eps:.2f} xe={p.n_vehicles:2d} mean={k['mean_e2e']:.3f}s "
                  f"đạt hạn={k['ok_pct']:.1f}% loss={agent.loss_ema} ({time.time()-t0:.0f}s)", flush=True)
    agent.save(a.out)

    # Đánh giá trên các seed KHÔNG dùng khi huấn luyện, ở nhiều mức tải
    report = {}
    for label, n_veh, cores, cloud in (("tải vừa (25 xe)", 25, 2, True), ("tải cao (45 xe)", 45, 2, True),
                                       ("quá tải (60 xe, 1 lõi/RSU)", 60, 1, True),
                                       ("quá tải, KHÔNG có Cloud (60 xe, 1 lõi/RSU)", 60, 1, False)):
        p = EnvParams(n_vehicles=n_veh, cores=cores, cloud_enabled=cloud)
        res = {}
        for name, cls in HEURISTICS.items():
            res[name] = evaluate(cls, p, seeds=range(5000, 5006))
        res["dqn"] = evaluate(lambda: DQNPolicy(a.out), p, seeds=range(5000, 5006))
        report[label] = res
        print(f"\n== {label} ==")
        print(f"{'chính sách':<14}{'mean(s)':>9}{'p95(s)':>9}{'đạt hạn %':>11}")
        for name, r in res.items():
            print(f"{name:<14}{r['mean_s']:>9.3f}{r['p95_s']:>9.3f}{r['ok_pct']:>11.2f}")
    Path("outputs").mkdir(exist_ok=True)
    Path(a.report).write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print("\nĐã lưu", a.out, "và", a.report)


if __name__ == "__main__":
    main()
