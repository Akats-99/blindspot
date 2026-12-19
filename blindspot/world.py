"""Thế giới buồng lái nhìn từ trên xuống: xe của bạn + các vật xung quanh + 4 camera (trước/trái/phải/sau).

Hệ toạ độ ego (m): +x sang phải, +y về phía trước, gốc ở tâm xe.
Mỗi 0.5 s mỗi camera tạo một khung hình:
  - Service 1 (early-exit): không có vật trong phạm vi cảnh báo => không gửi lên RSU.
  - Ngược lại khung hình đi qua DAG S2||S3 -> S4 trên các RSU (xem rsu_env.py); kết quả cảnh báo chỉ
    hiện sau độ trễ E2E mô phỏng (trễ quá hạn chót thì đánh dấu muộn).
Camera thực tế (webcam/ảnh) có thể "tiêm" đối tượng thật vào thế giới qua `inject_live`.
"""
import math
import random
import time

from . import config
from .risk_mlp import HybridRisk, level_of
from .rsu_env import RSUEnv

# loại: (rộng, dài, trọng số sinh ngẫu nhiên)
KINDS = {
    "nguoi di bo": (0.5, 0.5, 3), "xe may": (0.8, 2.0, 3), "xe dap": (0.6, 1.8, 2),
    "o to": (1.9, 4.5, 5), "xe ba gac": (1.6, 3.0, 1), "xe tai": (2.5, 8.0, 1),
}
LANES = (-3.5, 0.0, 3.5)
FRAME_PERIOD = 0.5
TARGET_OBJECTS = 9
LIVE_TTL_S = 2.0
ORDER = {"AN TOAN": 0, "CANH BAO": 1, "NGUY HIEM": 2}


def in_range(direction, x, y):
    """Phạm vi cảnh báo của từng camera (cổng của Service 1)."""
    if direction == "front":
        return abs(x) <= 5.0 and 0.0 < y <= 35.0
    if direction == "rear":
        return abs(x) <= 5.0 and -35.0 <= y < 0.0
    if direction == "left":
        return -10.0 <= x <= -0.9 and -14.0 <= y <= 8.0
    return 0.9 <= x <= 10.0 and -14.0 <= y <= 8.0           # right


def cam_to_ego(direction, lat, fwd):
    """Đổi toạ độ trong camera (lat: sang phải của camera, fwd: về phía trước camera) sang toạ độ ego."""
    return {"front": (lat, fwd), "rear": (-lat, -fwd),
            "right": (fwd, -lat), "left": (-fwd, lat)}[direction]


class Obj:
    _next = 0

    def __init__(self, kind, x, y, ux, uy):
        Obj._next += 1
        self.id = Obj._next
        self.kind, self.x, self.y, self.ux, self.uy = kind, x, y, ux, uy
        self.w, self.l, _ = KINDS[kind]


class CockpitWorld:
    def __init__(self, env: RSUEnv, risk: HybridRisk, follow=0, seed=7):
        self.env, self.risk = env, risk
        self.rng = random.Random(seed)
        self.signal = 0                                   # -1 trái, 0 tắt, +1 phải
        self.active_dir = "front"
        self.set_follow(follow)
        self.objs = []
        for _ in range(TARGET_OBJECTS):
            self._spawn(initial=True)
        self.next_frame = {d: self.env.now + i * 0.125 for i, d in enumerate(config.DIRECTIONS)}
        self.pending = {d: [] for d in config.DIRECTIONS}
        self.shown = {d: None for d in config.DIRECTIONS}
        self.last_result = {d: None for d in config.DIRECTIONS}
        self.live = {}                                     # hướng -> {"until", "objs"}
        self.lane_offset = 0.0

    # ------------------------------------------------------------------
    def set_follow(self, vid):
        vid = max(0, min(vid, len(self.env.vehicles) - 1))
        self.env.external_ids = {vid}
        self.follow = vid
        self.veh = self.env.vehicles[vid]

    @property
    def ego_speed(self):
        return self.veh.speed

    def _spawn(self, initial=False):
        r, ve = self.rng, self.ego_speed
        kind = r.choices(list(KINDS), weights=[v[2] for v in KINDS.values()])[0]
        if kind == "nguoi di bo":
            side = r.choice((-1, 1))
            x, ux, uy = side * r.uniform(4, 9), -side * r.uniform(0.8, 1.6), r.uniform(-0.3, 0.3)
            y = r.uniform(-25, 40) if initial else r.choice((r.uniform(30, 50), -r.uniform(25, 45)))
        else:
            lane = r.choice(LANES)
            x, ux = lane, (r.uniform(-1.0, 1.0) if r.random() < 0.15 else 0.0)
            if lane == 0.0:
                if r.random() < 0.5:           # xe chậm hơn phía trước, đang tiến lại gần
                    y, uy = r.uniform(15, 45), ve - r.uniform(1.5, 6)
                else:                          # xe nhanh hơn từ phía sau, đang vượt
                    y, uy = -r.uniform(15, 45), ve + r.uniform(1.5, 8)
            else:
                uy = ve + r.uniform(-6, 6)
                y = r.uniform(-30, 35) if initial else (-r.uniform(25, 45) if uy > ve else r.uniform(25, 45))
            if kind in ("xe may", "xe dap"):
                x += r.choice((-1.2, 1.2))
        o = Obj(kind, x, y, ux, uy)
        if initial and abs(o.x) < 2.5 and abs(o.y) < 6:     # đừng sinh đè lên xe mình
            o.y += 12 if o.y >= 0 else -12
        self.objs.append(o)

    # ------------------------------------------------------------------
    def _features(self, o):
        ve = self.ego_speed
        vx, vy = o.ux, o.uy - ve
        dist = max(0.1, math.hypot(o.x, o.y))
        closing = -(o.x * vx + o.y * vy) / dist
        ttc = dist / closing if closing > 0.3 else float("inf")
        toward = 1.0 if (self.signal * (1 if o.x > 0 else -1) > 0 and abs(o.x) > 1.0) else 0.0
        return dist, closing, ttc, toward

    def _assess(self, kind, x, y, dist, closing, ttc, toward):
        s = self.risk.score(dist, closing, ttc, x, y, kind, self.ego_speed, toward)
        return s

    def _make_report(self, direction):
        items = []
        for o in self.objs:
            if not in_range(direction, o.x, o.y):
                continue
            dist, closing, ttc, toward = self._features(o)
            s = self._assess(o.kind, o.x, o.y, dist, closing, ttc, toward)
            items.append({"id": o.id, "kind": o.kind, "dist": dist, "closing": closing,
                          "ttc": None if math.isinf(ttc) else ttc, "risk": s["risk"],
                          "mlp": s["mlp"], "level": s["level"]})
        return items

    # ------------------------------------------------------------------
    def step(self):
        env = self.env
        env.step()
        dt, ve = env.p.dt, self.ego_speed
        for o in self.objs:
            same_lane = abs(o.x) < 1.6
            if same_lane and 0 < o.y < 9 and o.uy < ve:
                o.uy = ve                                   # xe phía trước giữ khoảng cách, không đâm xuyên
            if same_lane and -12 < o.y < 0 and o.uy > ve and o.ux == 0.0:
                o.ux = self.rng.choice((-1.8, 1.8))         # xe phía sau chuyển làn để vượt (qua điểm mù)
            if o.ux != 0.0 and o.kind != "nguoi di bo" and abs(o.x) >= 3.4 and abs(o.x) <= 3.7 \
                    and not (-12 < o.y < 0 and abs(o.x) < 1.6):
                o.ux = 0.0                                  # đã vào làn kề, đi thẳng
            o.x += o.ux * dt
            o.y += (o.uy - ve) * dt
        keep = [o for o in self.objs if abs(o.y) <= 60 and abs(o.x) <= 15]
        self.objs = keep
        while len(self.objs) < TARGET_OBJECTS:
            self._spawn()

        now_wall = time.monotonic()
        self.live = {d: v for d, v in self.live.items() if v["until"] > now_wall}
        for d in config.DIRECTIONS:
            if env.now >= self.next_frame[d]:
                self.next_frame[d] += FRAME_PERIOD
                if d in self.live:                          # hướng này đang dùng camera thật
                    continue
                items = self._make_report(d)
                res = env.process_frame(self.veh, d, bool(items))
                self.last_result[d] = res
                self.pending[d].append({"ready": env.now + res["e2e"], "items": items, "res": res,
                                        "late": res["e2e"] > env.p.deadline})
            ready = [p for p in self.pending[d] if p["ready"] <= env.now]
            if ready:
                self.shown[d] = ready[-1]
                self.pending[d] = [p for p in self.pending[d] if p["ready"] > env.now]

    # ------------------------------------------------------------------
    def inject_live(self, direction, dets, res=None):
        """dets: list dict {id, cls, conf, lat, fwd, dist, closing, ttc, risk, mlp, level, bbox, pos}"""
        objs = []
        for d in dets:
            x, y = cam_to_ego(direction, d["lat"], d["fwd"])
            w, l = KINDS.get(d["cls"], (1.0, 2.0, 0))[:2]
            objs.append({**d, "x": x, "y": y, "w": w, "l": l})
        self.live[direction] = {"until": time.monotonic() + LIVE_TTL_S, "objs": objs, "res": res}

    # ------------------------------------------------------------------
    def snapshot(self):
        env = self.env
        hidden_dirs = list(self.live)
        shown_state = {}                                    # id vật mô phỏng -> trạng thái hiển thị
        dirs = {}
        for d in config.DIRECTIONS:
            sh = self.shown[d]
            top, level = None, "AN TOAN"
            if d in self.live:
                items = [{"id": o["id"], "kind": o["cls"], "dist": o["dist"], "ttc": o["ttc"],
                          "risk": o["risk"], "level": o["level"], "closing": o["closing"]}
                         for o in self.live[d]["objs"]]
            else:
                items = sh["items"] if sh else []
            for it in items:
                if d not in self.live:
                    cur = shown_state.get(it["id"])
                    if cur is None or it["risk"] > cur["risk"]:
                        shown_state[it["id"]] = it
                if top is None or it["risk"] > top["risk"]:
                    top = it
            if top:
                level = top["level"]
            res = self.last_result[d] if d not in self.live else self.live[d].get("res")
            dirs[d] = {"level": level, "risk": top["risk"] if top else 0.0, "top": top,
                       "late": bool(sh and sh["late"]) and d not in self.live,
                       "result": _result_view(res, env), "live": d in self.live}

        objects = []
        for o in self.objs:
            if any(in_range(d, o.x, o.y) for d in hidden_dirs):
                continue
            st = shown_state.get(o.id)
            objects.append({"id": o.id, "kind": o.kind, "label": config.DISPLAY_VN[o.kind], "x": o.x, "y": o.y,
                            "w": o.w, "l": o.l, "risk": st["risk"] if st else 0.0,
                            "level": st["level"] if st else "AN TOAN", "dist": math.hypot(o.x, o.y),
                            "ttc": st["ttc"] if st else None, "live": False})
        for d, v in self.live.items():
            for o in v["objs"]:
                objects.append({"id": f"L{d}{o['id']}", "kind": o["cls"], "label": config.DISPLAY_VN.get(o["cls"], o["cls"]),
                                "x": o["x"], "y": o["y"], "w": o["w"], "l": o["l"], "risk": o["risk"],
                                "level": o["level"], "dist": o["dist"], "ttc": o["ttc"], "live": True})

        best_d = max(config.DIRECTIONS, key=lambda d: (ORDER[dirs[d]["level"]], dirs[d]["risk"]))
        b = dirs[best_d]
        alert = {"dir": best_d, "dir_vn": config.DIR_VN[best_d], "level": b["level"], "risk": b["risk"],
                 "top": None, "result": b["result"]}
        if b["top"]:
            t = b["top"]
            alert["top"] = {"label": config.DISPLAY_VN.get(t["kind"], t["kind"]), "dist": t["dist"],
                            "ttc": t["ttc"], "risk": t["risk"]}
        last = [r for r in self.last_result.values() if r]
        e2e = max(last, key=lambda r: r["t"])["e2e"] if last else 0.0
        return {"dirs": dirs, "objects": objects, "alert": alert,
                "ego": {"speed_kmh": self.ego_speed * 3.6, "signal": self.signal,
                        "rsu": self.veh.nearest, "e2e": e2e, "active_dir": self.active_dir, "follow": self.follow}}


def _result_view(res, env):
    if not res:
        return None
    if res["early"]:
        return {"early": True, "e2e": res["e2e"], "s1_ms": res["s1_ms"]}
    pipe = res["s2"]["exec_ms"] + res["s2"]["load_ms"] + res["s4"]["exec_ms"]
    return {"early": False, "e2e": res["e2e"], "s1_ms": res["s1_ms"], "s2": res["s2"], "s3": res["s3"],
            "s4": res["s4"], "down_ms": res["down_ms"], "fusion_ms": res["fusion_ms"], "rsu": res["rsu"],
            "pipeline_ms": pipe, "handover": res["handover"], "t": res["t"]}
