"""Ghép 3 service thành một pipeline xử lý từng khung hình và đo thời gian từng bước."""
import time

import cv2
import numpy as np

from . import config
from .alert import Alerter
from .detector import YoloDetector
from .fusion import fuse, overall_level
from .motion import MotionDetector
from .risk import DANGER, ORDER, SAFE, WARNING, RiskAssessor
from .sensor import SimulatedRadar

COLORS = {SAFE: (80, 200, 80), WARNING: (0, 190, 255), DANGER: (40, 40, 255)}


class BlindSpotPipeline:
    def __init__(self, frame_w, frame_h, model_path=config.MODEL_PATH, use_gate=True,
                 conf=config.CONF, device=None):
        self.w, self.h = frame_w, frame_h
        self.motion = MotionDetector()
        self.detector = YoloDetector(model_path, conf=conf, device=device)
        self.risk = RiskAssessor(frame_w, frame_h)
        self.radar = SimulatedRadar()
        self.alerter = Alerter()
        self.use_gate = use_gate
        self.tracks = []

    def process(self, frame, t):
        tm = {}
        t0 = time.perf_counter()

        # Service 1: phát hiện chuyển động trong phạm vi cảnh báo
        active, ratio = self.motion.update(frame)
        tm["s1_motion_ms"] = (time.perf_counter() - t0) * 1000
        run_yolo = (not self.use_gate) or self.motion.should_run_yolo(active)

        tracks = []
        if run_yolo:
            # Service 2: YOLO + tracking
            t1 = time.perf_counter()
            dets = self.detector.detect(frame)
            tm["s2_yolo_ms"] = (time.perf_counter() - t1) * 1000
            tracks = self.risk.assess(dets, t)
            # Service 3: radar (mô phỏng)
            t2 = time.perf_counter()
            radar = self.radar.measure(tracks)
            tm["s3_radar_ms"] = (time.perf_counter() - t2) * 1000
            # Hợp nhất
            t3 = time.perf_counter()
            tracks = fuse(tracks, radar)
            tm["fusion_ms"] = (time.perf_counter() - t3) * 1000
        self.tracks = tracks

        level = overall_level(tracks)
        worst = max(tracks, key=lambda x: ORDER[x.level], default=None)
        detail = f"{worst.cls_name} #{worst.track_id}, d={worst.dist_m:.1f}m: {worst.reason}" if worst and worst.level != SAFE else ""
        event = self.alerter.update(level, t, detail)
        tm["total_ms"] = (time.perf_counter() - t0) * 1000
        return {"level": level, "tracks": tracks, "motion_ratio": ratio, "yolo_ran": run_yolo,
                "timings": tm, "event": event}

    def draw(self, frame, res):
        out = frame.copy()
        layer = out.copy()
        for poly, col in ((config.WARNING_RANGE, (0, 200, 255)), (config.BLIND_SPOT, (60, 60, 255))):
            pts = np.array([(int(x * self.w), int(y * self.h)) for x, y in poly], np.int32)
            cv2.fillPoly(layer, [pts], col)
            cv2.polylines(out, [pts], True, col, 2)
        out = cv2.addWeighted(layer, 0.18, out, 0.82, 0)

        for t in res["tracks"]:
            x1, y1, x2, y2 = [int(v) for v in t.bbox]
            col = COLORS[t.level]
            cv2.rectangle(out, (x1, y1), (x2, y2), col, 3)
            ttc = f" TTC {t.ttc_s:.1f}s" if t.ttc_s != float("inf") else ""
            label = f"{t.cls_name} #{t.track_id} {t.dist_m:.1f}m{ttc}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            cv2.rectangle(out, (x1, max(0, y1 - th - 8)), (x1 + tw + 6, y1), col, -1)
            cv2.putText(out, label, (x1 + 3, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (0, 0, 0), 1, cv2.LINE_AA)

        lvl = res["level"]
        cv2.rectangle(out, (0, 0), (self.w, 44), COLORS[lvl] if lvl != SAFE else (50, 50, 50), -1)
        txt = {SAFE: "AN TOAN", WARNING: "CANH BAO: co xe tien lai diem mu",
               DANGER: "NGUY HIEM! XE TRONG DIEM MU"}[lvl]
        cv2.putText(out, txt, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (255, 255, 255), 2, cv2.LINE_AA)
        info = f"motion {res['motion_ratio']*100:.1f}% | YOLO {'ON' if res['yolo_ran'] else 'skip'} | {res['timings']['total_ms']:.0f} ms"
        cv2.putText(out, info, (12, self.h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (255, 255, 255), 1, cv2.LINE_AA)
        return out
