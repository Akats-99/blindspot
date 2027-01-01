"""Phiên làm việc: mô phỏng, DQN/RSU, rủi ro lai và YOLO cho camera thực."""

import math
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from blindspot import config, settings, zones
from blindspot.runlog import RunLogger
from blindspot.detector import YoloDetector
from blindspot.dqn import DQNPolicy
from blindspot.motion import MotionDetector
from blindspot.risk import RiskAssessor
from blindspot.risk_mlp import HybridRisk
from blindspot.rsu_env import HEURISTICS, EnvParams, RSUEnv
from blindspot.world import CockpitWorld, cam_to_ego
from schemas import ControlReq, ResetReq

ALGO_LABEL = {"dqn": "Đề xuất (Double Dueling DQN)", "ect": "Tham lam ECT (thời gian hoàn thành ước lượng)",
              "nearest_busy": "Gần nhất, bận thì chuyển", "nearest": "Luôn gần nhất", "random": "Ngẫu nhiên"}


class Session:
    def __init__(self):
        self.lock = threading.RLock()
        self.risk = HybridRisk()
        self.dqn_policy = DQNPolicy() if DQNPolicy.available() else None
        self.episode = -1
        self.detectors, self.motion, self.assessors = {}, {}, {}
        self.model_path = config.MODEL_PATH
        self.wing_mode = "merged"
        self.frame_ctr, self.last_had_obj, self.last_ts = {}, {}, {}
        self.traffic = settings.traffic(settings.load()[0])
        self.reset(ResetReq(**settings.defaults(settings.load()[0])))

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
            cfg, warns = settings.load()                 # nạp lại inputs/params.yaml mỗi lần Reset
            settings.apply_wings(cfg, warns)
            extra = settings.env_overrides(cfg, warns)
            if warns:
                note = ((note + " | ") if note else "") + "inputs/params.yaml: " + "; ".join(warns)
            p = EnvParams(n_vehicles=max(2, min(80, req.n_vehicles)), speed_kmh=max(0.0, min(120.0, req.speed_kmh)),
                          rsu_spacing=max(150.0, min(600.0, req.rsu_spacing)), cloud_enabled=req.cloud, **extra)
            self.env = RSUEnv(p, seed=1 + self.episode, policy=policy)
            self.env.set_traffic(**self.traffic)             # giữ cài đặt giao thông qua các lần Reset
            if getattr(self, "logger", None):
                self.logger.close()                          # chốt kết quả lần chạy trước
            self.logger = RunLogger(
                self.env, cfg.get("ten_bai_toan", "Canh_bao_diem_mu"),
                f"thuat_toan={algo}; tinh_huong={req.scenario}; so_o_to={p.n_vehicles}; toc_do_kmh={p.speed_kmh}; "
                f"rsu_spacing_m={p.rsu_spacing}; cloud={p.cloud_enabled}; giao_thong={self.traffic}")
            self.env.on_record = self.logger.add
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
            changed = {k: getattr(c, k) for k in self.traffic if getattr(c, k) is not None}
            if changed:
                self.env.set_traffic(**changed)
                self.traffic.update(changed)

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
                "cockpit": w.snapshot(), "kpis": env.kpis(), "rsus": env.rsu_state(), "cloud": env.cloud_state(), "road_len": env.L,
                "vehicles": [{"id": v.id, "x": v.x, "nearest": v.nearest, "stopped": v.stopped} for v in env.vehicles],
                "others": [{"kind": o["kind"], "x": o["x"]} for o in env.others], "traffic": dict(self.traffic),
                "links": links, "history": hist, "model": Path(self.model_path).name,
            }

    # ------------------------------------------------------------------ camera thực tế
    ALLOWED_MODELS = ("yolov8n.pt", "yolov8s.pt", "yolov8m.pt")      # n nhanh nhất, m chính xác nhất (tự tải lần đầu)

    def _detector(self, key, road=True, model=None):
        path = model if model in self.ALLOWED_MODELS else self.model_path
        if (key, path) not in self.detectors:
            self.detectors[(key, path)] = YoloDetector(path, road=road)
        return self.detectors[(key, path)]

    def detect(self, data: bytes, direction: str, track: bool, imgsz: int, conf: float,
               model: str = "", ts: float | None = None):
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return {"error": "Không đọc được ảnh"}
        if direction not in config.DIRECTIONS:
            direction = "front"
        H, W = frame.shape[:2]
        with self.lock:
            t = ts if ts is not None else time.monotonic()      # ts = thời gian trong video (chế độ từng khung)
            key = direction if track else "still"
            det = self._detector(key, model=model)
            if track and ts is not None:                         # video lặp lại từ đầu: xoá trạng thái tracker/rủi ro cũ
                if ts < self.last_ts.get(direction, -1.0) - 0.5:
                    det.reset()
                    self.assessors = {k: v for k, v in self.assessors.items() if k[0] != direction}
                    self.motion.pop(direction, None)
                self.last_ts[direction] = ts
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
                variant = self.world.wing_variant()
                blind = bool(zones.in_any_wing(ex, ey, variant))
                wing = next((sd for sd in ("left", "right") if zones.in_wing(ex, ey, sd, variant)), None)
                s = self.risk.score(tr.dist_m, tr.closing_ms, tr.ttc_s, ex, ey, tr.cls_name,
                                    self.world.ego_speed, toward, blind=blind)
                deg = math.degrees(az)
                pos = "Trực diện" if abs(deg) < 12 else ("Bên trái" if deg < 0 else "Bên phải")
                item = {"id": tr.track_id, "cls": tr.cls_name, "label": config.DISPLAY_VN.get(tr.cls_name, tr.cls_name),
                        "conf": tr.conf, "bbox": [x1 / W, y1 / H, x2 / W, y2 / H], "dist": tr.dist_m,
                        "closing": tr.closing_ms, "ttc": ttc, "risk": s["risk"], "mlp": s["mlp"],
                        "level": s["level"], "pos": pos, "wing": wing}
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
                    "rsu_name": None if rsu is None else ("Cloud" if res.get("cloud") else f"S{rsu}"), "model": Path(self.model_path).name,
                    "imgsz": imgsz, "model": Path(model if model in self.ALLOWED_MODELS else self.model_path).name, "algo_label": ALGO_LABEL[self.algo]}
