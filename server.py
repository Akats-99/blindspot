"""Máy chủ FastAPI cho giao diện "Blind-Spot Cockpit".

Chạy:  python server.py          (mở http://127.0.0.1:8000)
Toàn bộ logic (YOLO, DQN, RSU, rủi ro lai) là Python; thư mục web/ chỉ chứa giao diện HTML/JS.
"""
import math
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from blindspot import config, zones
from blindspot.detector import YoloDetector
from blindspot.dqn import DQNPolicy
from blindspot.motion import MotionDetector
from blindspot.risk import RiskAssessor
from blindspot.risk_mlp import HybridRisk
from blindspot.rsu_env import HEURISTICS, EnvParams, RSUEnv
from blindspot.world import CockpitWorld, cam_to_ego

ROOT = Path(__file__).resolve().parent
ALGO_LABEL = {"dqn": "Đề xuất (Double Dueling DQN)", "ect": "Tham lam ECT (thời gian hoàn thành ước lượng)",
              "nearest_busy": "Gần nhất, bận thì chuyển", "nearest": "Luôn gần nhất", "random": "Ngẫu nhiên"}


class ResetReq(BaseModel):
    algo: str = "dqn"
    n_vehicles: int = 25
    speed_kmh: float = 50.0
    rsu_spacing: float = 300.0
    follow: int = 0
    scenario: str = "normal"


class ControlReq(BaseModel):
    signal: int | None = None
    active_dir: str | None = None
    follow: int | None = None
    gear: str | None = None
    wing_mode: str | None = None


class StepReq(BaseModel):
    n: int = 1


class Session:
    def __init__(self):
        self.lock = threading.RLock()
        self.risk = HybridRisk()
        self.dqn_policy = DQNPolicy() if DQNPolicy.available() else None
        self.episode = -1
        self.detectors, self.motion, self.assessors = {}, {}, {}
        self.model_path = config.MODEL_PATH
        self.wing_mode = "merged"
        self.frame_ctr, self.last_had_obj = {}, {}
        self.reset(ResetReq())

    # ------------------------------------------------------------------
    def _policy(self, algo):
        if algo == "dqn":
            if self.dqn_policy is not None:
                return self.dqn_policy, "dqn", None
            return HEURISTICS["ect"](), "ect", "Chưa có models/dqn_offload.pt (chạy train_dqn.py): tạm dùng ECT."
        return HEURISTICS.get(algo, HEURISTICS["ect"])(), algo if algo in HEURISTICS else "ect", None

    def reset(self, req: ResetReq):
        with self.lock:
            self.episode += 1
            policy, algo, note = self._policy(req.algo)
            p = EnvParams(n_vehicles=max(2, min(80, req.n_vehicles)), speed_kmh=max(0.0, min(120.0, req.speed_kmh)),
                          rsu_spacing=max(150.0, min(600.0, req.rsu_spacing)))
            self.env = RSUEnv(p, seed=1 + self.episode, policy=policy)
            self.world = CockpitWorld(self.env, self.risk, follow=req.follow, seed=7 + self.episode,
                                     scenario=req.scenario, wing_mode=self.wing_mode)
            self.algo, self.note = algo, note
            self.requested_algo = req.algo
            for d in self.assessors.values():
                d.clear() if hasattr(d, "clear") else None

    def step(self, n=1):
        with self.lock:
            for _ in range(max(1, min(50, n))):
                self.world.step()

    def control(self, c: ControlReq):
        with self.lock:
            if c.signal is not None:
                self.world.signal = max(-1, min(1, c.signal))
            if c.active_dir in config.DIRECTIONS:
                self.world.set_active_dir(c.active_dir)
            if c.gear is not None:
                self.world.set_gear(c.gear)
            if c.wing_mode is not None:
                self.world.set_wing_mode(c.wing_mode)
                self.wing_mode = self.world.wing_mode
            if c.follow is not None:
                self.world.set_follow(c.follow)

    def snapshot(self):
        with self.lock:
            env, w = self.env, self.world
            hist = [{"t": t, "e2e": e, "early": early, "dir": d}
                    for (t, e, vid, d, early) in env.history if vid == w.follow][-150:]
            links = [{"vid": v, "rsu": r} for (t, v, r) in env.links if env.now - t < 0.8][-40:]
            return {
                "episode": self.episode, "t": env.now, "algo": self.algo, "requested_algo": self.requested_algo,
                "algo_label": ALGO_LABEL[self.algo], "note": self.note,
                "params": {"n_vehicles": env.p.n_vehicles, "speed_kmh": env.p.speed_kmh,
                           "rsu_spacing": env.p.rsu_spacing, "deadline": env.p.deadline},
                "dqn_available": self.dqn_policy is not None,
                "cockpit": w.snapshot(), "kpis": env.kpis(), "rsus": env.rsu_state(), "road_len": env.L,
                "vehicles": [{"id": v.id, "x": v.x, "nearest": v.nearest} for v in env.vehicles],
                "links": links, "history": hist, "model": Path(self.model_path).name,
            }

    # ------------------------------------------------------------------ camera thực tế
    def _detector(self, key, road=True):
        if key not in self.detectors:
            self.detectors[key] = YoloDetector(self.model_path, road=road)
        return self.detectors[key]

    def detect(self, data: bytes, direction: str, track: bool, imgsz: int, conf: float):
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return {"error": "Không đọc được ảnh"}
        if direction not in config.DIRECTIONS:
            direction = "front"
        H, W = frame.shape[:2]
        with self.lock:
            t = time.monotonic()
            key = direction if track else "still"
            det = self._detector(key)
            # --- Service 1: cổng chuyển động (chỉ khi là luồng camera) ---
            early = False
            if track:
                md = self.motion.setdefault(direction, MotionDetector())
                active, _ = md.update(frame)
                early = not md.should_run_yolo(active)
                # xe/vật đứng yên (xe đỗ lề) không tạo chuyển động: giữ YOLO chạy nếu khung trước có vật, và mỗi 8 khung
                n = self.frame_ctr[direction] = self.frame_ctr.get(direction, 0) + 1
                if early and (self.last_had_obj.get(direction) or n % 8 == 0):
                    early = False
            tracks, yolo_ms, s4_ms = [], 0.0, 0.0
            if not early:
                t0 = time.perf_counter()
                dets = det.detect(frame, conf=conf, imgsz=imgsz, track=track)
                yolo_ms = (time.perf_counter() - t0) * 1000
                akey = (direction, W, H) if track else None
                asr = self.assessors.get(akey) if track else None
                if asr is None:
                    asr = RiskAssessor(W, H)
                    if track:
                        self.assessors[akey] = asr
                tracks = asr.assess(dets, t)
            out, live = [], []
            focal = config.FOCAL_RATIO * W
            t1 = time.perf_counter()
            for tr in tracks:
                x1, y1, x2, y2 = tr.bbox
                az = math.atan2((x1 + x2) / 2 - W / 2, focal)
                lat, fwd = tr.dist_m * math.sin(az), tr.dist_m * math.cos(az)
                ex, ey = cam_to_ego(direction, lat, fwd)
                toward = 1.0 if (self.world.signal * (1 if ex > 0 else -1) > 0 and abs(ex) > 1.0) else 0.0
                ttc = None if math.isinf(tr.ttc_s) else tr.ttc_s
                blind = bool(zones.in_any_wing(ex, ey, self.world.wing_variant()))
                s = self.risk.score(tr.dist_m, tr.closing_ms, tr.ttc_s, ex, ey, tr.cls_name,
                                    self.world.ego_speed, toward, blind=blind)
                deg = math.degrees(az)
                pos = "Trực diện" if abs(deg) < 12 else ("Bên trái" if deg < 0 else "Bên phải")
                item = {"id": tr.track_id, "cls": tr.cls_name, "label": config.DISPLAY_VN.get(tr.cls_name, tr.cls_name),
                        "conf": tr.conf, "bbox": [x1 / W, y1 / H, x2 / W, y2 / H], "dist": tr.dist_m,
                        "closing": tr.closing_ms, "ttc": ttc, "risk": s["risk"], "mlp": s["mlp"],
                        "level": s["level"], "pos": pos}
                out.append(item)
                live.append({**item, "lat": lat, "fwd": fwd})
            s4_ms = (time.perf_counter() - t1) * 1000
            if track:
                self.last_had_obj[direction] = bool(tracks)
            override = {"yolo": max(yolo_ms, 1.0) / 1000.0, "risk": max(s4_ms, 0.5) / 1000.0}
            res = self.env.process_frame(self.world.veh, direction, not early, override)
            if track:
                self.world.inject_live(direction, live, res)
            else:
                self.world.inject_live(direction, live, res)
            level = max((o["level"] for o in out), key=lambda l: {"AN TOAN": 0, "CANH BAO": 1, "NGUY HIEM": 2}[l],
                        default="AN TOAN")
            rsu = None if res["early"] else res["rsu"]
            return {"w": W, "h": H, "direction": direction, "direction_vn": config.DIR_VN[direction],
                    "detections": out, "level": level, "early_exit": early,
                    "yolo_ms": yolo_ms, "s4_ms": s4_ms, "pipeline_ms": yolo_ms + s4_ms, "e2e_s": res["e2e"],
                    "rsu_name": None if rsu is None else f"S{rsu}", "model": Path(self.model_path).name,
                    "imgsz": imgsz, "algo_label": ALGO_LABEL[self.algo]}


session = Session()
app = FastAPI(title="Blind-Spot Cockpit")


@app.post("/api/reset")
def api_reset(req: ResetReq):
    session.reset(req)
    return session.snapshot()


@app.post("/api/step")
def api_step(req: StepReq):
    session.step(req.n)
    return session.snapshot()


@app.get("/api/state")
def api_state():
    return session.snapshot()


@app.post("/api/control")
def api_control(req: ControlReq):
    session.control(req)
    return session.snapshot()


@app.post("/api/detect")
async def api_detect(request: Request, direction: str = "front", track: int = 1, imgsz: int = 320,
                     conf: float = 0.25):
    data = await request.body()
    return await run_in_threadpool(session.detect, data, direction, bool(track), imgsz, conf)


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
