"""Đánh giá rủi ro: vị trí so với điểm mù, khoảng cách ước lượng, tốc độ tiến lại, TTC."""
from collections import deque
from dataclasses import dataclass, field

from . import config
from .motion import polygon_mask

SAFE, WARNING, DANGER = "AN TOAN", "CANH BAO", "NGUY HIEM"
ORDER = {SAFE: 0, WARNING: 1, DANGER: 2}


@dataclass
class TrackInfo:
    track_id: int
    cls_name: str
    conf: float
    bbox: tuple
    dist_m: float
    closing_ms: float          # m/s, dương = đang lại gần
    ttc_s: float               # inf nếu không lại gần
    in_blind: bool
    in_warn: bool
    moving: bool
    level: str = SAFE
    reason: str = ""
    radar: dict = field(default_factory=dict)


class RiskAssessor:
    def __init__(self, frame_w, frame_h):
        self.w, self.h = frame_w, frame_h
        self.blind = polygon_mask(config.BLIND_SPOT, frame_w, frame_h) > 0
        self.warn = polygon_mask(config.WARNING_RANGE, frame_w, frame_h) > 0
        self.focal = config.FOCAL_RATIO * frame_w
        self.hist = {}   # track_id -> deque[(t, cx, cy, dist)]

    def _overlap(self, mask, bbox):
        x1, y1, x2, y2 = [int(round(v)) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(self.w, x2), min(self.h, y2)
        if x2 <= x1 or y2 <= y1:
            return 0.0
        return float(mask[y1:y2, x1:x2].mean())

    def assess(self, dets, t):
        infos = []
        seen = set()
        for d in dets:
            x1, y1, x2, y2 = d.bbox
            h_px = max(1.0, y2 - y1)
            real_h = config.REAL_HEIGHT_M.get(d.cls_name, config.DEFAULT_HEIGHT_M)
            dist = self.focal * real_h / h_px
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2

            hist = self.hist.setdefault(d.track_id, deque(maxlen=64))
            if hist:                                   # làm mượt khoảng cách (EMA)
                dist = 0.5 * hist[-1][3] + 0.5 * dist
            hist.append((t, cx, cy, dist))
            seen.add(d.track_id)

            # So với mốc cũ nhất trong cửa sổ thời gian
            old = next((p for p in hist if t - p[0] <= config.HIST_WINDOW_S), hist[0])
            dt = t - old[0]
            closing, speed_frac = 0.0, 0.0
            if dt >= 0.3:
                closing = (old[3] - dist) / dt
                speed_frac = (((cx - old[1]) ** 2 + (cy - old[2]) ** 2) ** 0.5
                              / self.w / dt)
            moving = speed_frac > config.MOVING_FRAC_PER_S or abs(closing) > config.CLOSING_MIN_MS
            ttc = dist / closing if closing > 0.3 else float("inf")

            in_blind = (self._overlap(self.blind, d.bbox) >= config.OVERLAP_IN_ZONE
                        and dist <= config.BLIND_MAX_DIST_M)
            in_warn = in_blind or self._overlap(self.warn, d.bbox) >= config.OVERLAP_IN_ZONE

            level, reason = SAFE, ""
            if in_blind and moving:
                level, reason = DANGER, "dang di chuyen trong diem mu"
            elif in_blind:
                level, reason = WARNING, "vat dung yen trong diem mu"
            elif in_warn and closing > config.CLOSING_MIN_MS and ttc < config.TTC_WARN_S:
                level, reason = WARNING, f"tien lai gan, TTC={ttc:.1f}s"
            elif in_warn and closing > config.CLOSING_MIN_MS:
                level, reason = WARNING, "tien lai gan diem mu"

            infos.append(TrackInfo(d.track_id, d.cls_name, d.conf, d.bbox, dist, closing,
                                   ttc, in_blind, in_warn, moving, level, reason))

        for tid in list(self.hist):                    # dọn track đã mất
            if tid not in seen and t - self.hist[tid][-1][0] > 2.0:
                del self.hist[tid]
        return infos
