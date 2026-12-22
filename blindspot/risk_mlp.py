"""Rủi ro lai: luật TTC kết hợp MLP nhỏ.

risk = 1 - (1 - p_MLP) * (1 - TTC_WEIGHT * điểm_TTC)   (noisy-OR)
TTC_WEIGHT < 1: luật TTC một mình chỉ đủ nâng lên CẢNH BÁO; muốn NGUY HIỂM cần MLP đồng thuận
(TTC hướng tâm dễ báo nhầm khi vật đi lướt qua).

MLP học từ dữ liệu TỔNG HỢP (mô phỏng động học: dự báo vận tốc không đổi 3 s + gần sát + xi-nhan sang
phía có vật trong điểm mù). KHÔNG phải dữ liệu tai nạn thực tế; chỉ là cách học một hàm rủi ro mượt từ
đặc trưng đo có nhiễu. Suy luận chạy bằng NumPy (không cần PyTorch lúc chạy).
"""
import json
import math
from pathlib import Path

import numpy as np

from . import config, zones

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"
WEIGHTS = MODEL_DIR / "risk_mlp.npz"
KIND_GROUP = {"nguoi di bo": 0, "xe dap": 1, "xe may": 1, "o to": 2, "xe ba gac": 2,
              "xe tai": 3, "xe buyt": 3}
# (rộng, dài) m theo nhóm, dùng để dựng hộp va chạm khi sinh nhãn
GROUP_SIZE = {0: (0.5, 0.5), 1: (0.8, 2.0), 2: (1.8, 4.5), 3: (2.5, 9.0)}
N_IN = 13
EGO_HALF_W, EGO_HALF_L = 0.95, 2.25
TTC_WEIGHT = 0.6


def combine(p_mlp, ts):
    return 1 - (1 - p_mlp) * (1 - TTC_WEIGHT * ts)


def ttc_score(ttc):
    if ttc is None or not math.isfinite(ttc):
        return 0.0
    return float(min(1.0, max(0.0, 1.0 - ttc / config.TTC_HORIZON_S)))


def make_features(dist, closing, ttc, x, y, group, ego_speed, signal_toward, blind=None):
    """Vector đặc trưng (13 chiều). Dùng cả lúc huấn luyện (vector hoá) lẫn lúc suy luận.

    blind: cờ "vật nằm trong cánh cảnh báo" (0/1) theo dạng cánh đang dùng; None = dùng vùng ghép (merged).
    """
    dist, closing, ttc, x, y, group = map(np.asarray, (dist, closing, ttc, x, y, group))
    ttc = np.where(np.isfinite(ttc), ttc, 10.0)
    oh = np.stack([(group == g).astype(np.float32) for g in range(4)], axis=-1)
    if blind is None:
        blind = zones.in_any_wing(x, y, "merged")
    blind = np.asarray(blind).astype(np.float32)
    base = np.stack([
        np.clip(dist / 50.0, 0, 2), np.clip(closing / 15.0, -1, 1), np.clip(ttc, 0, 10) / 10.0,
        np.clip(np.abs(x) / 12.0, 0, 2), np.clip(x / 12.0, -2, 2), np.clip(y / 45.0, -2, 2), blind,
    ], axis=-1)
    tail = np.stack([np.clip(np.abs(np.asarray(ego_speed)) / 25.0, 0, 2),
                     np.asarray(signal_toward, dtype=np.float32)], axis=-1)
    return np.concatenate([base, oh, tail], axis=-1).astype(np.float32)


# ----------------------------- Sinh dữ liệu tổng hợp -----------------------------
def synth(n, rng):
    ve = np.where(rng.random(n) < 0.2, 0.0, rng.uniform(0, 25, n))      # 20% xe mình đang đứng yên
    grp = rng.choice(4, n, p=[0.25, 0.25, 0.35, 0.15])
    x = rng.uniform(-10, 10, n)
    y = rng.uniform(-35, 35, n)
    ux, uy = np.zeros(n), np.zeros(n)
    ped = grp == 0
    ux[ped] = rng.uniform(-1.6, 1.6, ped.sum()); uy[ped] = rng.uniform(-0.5, 0.5, ped.sum())
    two = grp == 1
    ux[two] = rng.normal(0, 0.6, two.sum()); uy[two] = rng.uniform(3, 15, two.sum())
    veh = grp >= 2
    ux[veh] = np.where(rng.random(veh.sum()) < 0.2, rng.uniform(-1.5, 1.5, veh.sum()), rng.normal(0, 0.3, veh.sum()))
    uy[veh] = ve[veh] + rng.uniform(-6, 6, veh.sum())
    # xe/xe máy đỗ sát lề (đứng yên) và một số xe đang nhập làn từ lề
    parked = (grp >= 1) & (rng.random(n) < 0.2)
    ux[parked], uy[parked] = 0.0, 0.0
    pull = parked & (rng.random(n) < 0.3)
    ux[pull] = -np.sign(x[pull]) * rng.uniform(0.8, 1.6, pull.sum())
    uy[pull] = rng.uniform(1.0, 4.0, pull.sum())
    vx, vy = ux, uy - ve                                   # vận tốc tương đối so với xe mình
    sig = rng.choice([-1, 0, 1], n, p=[0.15, 0.7, 0.15])
    signal_toward = ((sig * np.sign(x) > 0) & (np.abs(x) > 1.0)).astype(np.float32)

    # --- nhãn thật (không nhiễu) ---
    w = np.array([GROUP_SIZE[g][0] for g in range(4)])[grp]
    l = np.array([GROUP_SIZE[g][1] for g in range(4)])[grp]
    hit = np.zeros(n, bool)
    for t in np.arange(0.0, 3.01, 0.1):
        px, py = x + vx * t, y + vy * t
        hit |= (np.abs(px) <= EGO_HALF_W + w / 2 + 0.3) & (np.abs(py) <= EGO_HALF_L + l / 2 + 0.5)
    variant_front = rng.random(n) < 0.5                       # cánh dạng TRƯỚC hay SAU (ngẫu nhiên theo mẫu)
    blind = np.where(variant_front, zones.in_any_wing(x, y, "front"), zones.in_any_wing(x, y, "rear"))
    dist_true = np.hypot(x, y)
    label = hit | (blind & (signal_toward > 0)) | (dist_true < 2.5)

    # --- đặc trưng đo có nhiễu ---
    xm = x + rng.normal(0, 0.3, n) + 0.03 * dist_true * rng.normal(0, 1, n)
    ym = y + rng.normal(0, 0.3, n) + 0.03 * dist_true * rng.normal(0, 1, n)
    vxm, vym = vx + rng.normal(0, 0.5, n), vy + rng.normal(0, 0.5, n)
    d = np.hypot(xm, ym)
    closing = -(xm * vxm + ym * vym) / np.maximum(d, 0.1)
    ttc = np.where(closing > 0.3, d / np.maximum(closing, 0.3), np.inf)
    blind_m = np.where(variant_front, zones.in_any_wing(xm, ym, "front"), zones.in_any_wing(xm, ym, "rear"))
    feats = make_features(d, closing, ttc, xm, ym, grp, ve, signal_toward, blind=blind_m)
    return feats, label.astype(np.float32), ttc


# ----------------------------------- MLP (NumPy) -----------------------------------
class RiskMLP:
    def __init__(self, params):
        self.p = params

    def predict(self, X):
        h = np.tanh(X @ self.p["w1"] + self.p["b1"])
        h = np.tanh(h @ self.p["w2"] + self.p["b2"])
        z = h @ self.p["w3"] + self.p["b3"]
        return 1.0 / (1.0 + np.exp(-z[..., 0]))


def train_mlp(n_train=80000, n_test=15000, epochs=25, seed=0, save=WEIGHTS):
    import torch
    import torch.nn as nn
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    X, y, _ = synth(n_train, rng)
    Xt, yt, ttc_t = synth(n_test, np.random.default_rng(seed + 1))
    net = nn.Sequential(nn.Linear(N_IN, 32), nn.Tanh(), nn.Linear(32, 32), nn.Tanh(), nn.Linear(32, 1))
    opt = torch.optim.Adam(net.parameters(), lr=3e-3)
    Xtr, ytr = torch.from_numpy(X), torch.from_numpy(y)
    for ep in range(epochs):
        perm = torch.randperm(len(Xtr))
        for i in range(0, len(perm), 512):
            idx = perm[i:i + 512]
            loss = nn.functional.binary_cross_entropy_with_logits(net(Xtr[idx])[:, 0], ytr[idx])
            opt.zero_grad(); loss.backward(); opt.step()
    sd = {k: v.detach().numpy() for k, v in net.state_dict().items()}
    params = {"w1": sd["0.weight"].T, "b1": sd["0.bias"], "w2": sd["2.weight"].T, "b2": sd["2.bias"],
              "w3": sd["4.weight"].T, "b3": sd["4.bias"]}
    pred = RiskMLP(params).predict(Xt)

    def auc(score, label):
        order = np.argsort(score)
        ranks = np.empty(len(score)); ranks[order] = np.arange(1, len(score) + 1)
        pos = label > 0
        return float((ranks[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum()))

    ttc_pred = np.array([ttc_score(t) for t in ttc_t])
    hybrid = combine(pred, ttc_pred)
    def prf(pred_bool, lab):
        tp = float((pred_bool & (lab > 0)).sum()); fp = float((pred_bool & ~(lab > 0)).sum())
        fn = float((~pred_bool & (lab > 0)).sum())
        pr = tp / max(1.0, tp + fp); rc = tp / max(1.0, tp + fn)
        return {"precision": pr, "recall": rc, "f1": 2 * pr * rc / max(1e-9, pr + rc)}

    th = config.RISK_WARN
    metrics = {
        "note": "đánh giá trên dữ liệu TỔNG HỢP giữ lại, không phải dữ liệu thực; ngưỡng cảnh báo = %.2f" % th,
        "positive_rate": float(yt.mean()),
        "mlp": {**prf(pred > th, yt), "auc": auc(pred, yt)},
        "ttc_only": {**prf(ttc_pred > th, yt), "auc": auc(ttc_pred, yt)},
        "hybrid": {**prf(hybrid > th, yt), "auc": auc(hybrid, yt)},
    }
    Path(save).parent.mkdir(parents=True, exist_ok=True)
    np.savez(save, **params)
    Path(save).with_suffix(".json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False))
    return metrics


class HybridRisk:
    def __init__(self, path=WEIGHTS):
        if not Path(path).exists():
            train_mlp(save=path)                 # lần đầu: tự huấn luyện (vài giây)
        d = np.load(path)
        self.mlp = RiskMLP({k: d[k] for k in d.files})

    def score(self, dist, closing, ttc, x, y, cls_name, ego_speed, signal_toward, blind=None):
        g = KIND_GROUP.get(cls_name, 2)
        f = make_features(dist, closing, ttc, x, y, g, ego_speed, float(signal_toward), blind=blind)
        p = float(self.mlp.predict(f[None, :])[0])
        ts = ttc_score(ttc)
        risk = combine(p, ts)
        return {"risk": risk, "mlp": p, "ttc_score": ts, "level": level_of(risk)}


def level_of(risk):
    return "NGUY HIEM" if risk >= config.RISK_DANGER else ("CANH BAO" if risk >= config.RISK_WARN else "AN TOAN")


if __name__ == "__main__":
    print(json.dumps(train_mlp(), indent=2, ensure_ascii=False))
