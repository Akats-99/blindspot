"""Service 1: phát hiện có vật chuyển động trong phạm vi cảnh báo (nhẹ, chạy ngay trên xe)."""
import cv2
import numpy as np

from . import config


def polygon_mask(poly_norm, w, h):
    pts = np.array([(int(x * w), int(y * h)) for x, y in poly_norm], np.int32)
    m = np.zeros((h, w), np.uint8)
    cv2.fillPoly(m, [pts], 255)
    return m


class MotionDetector:
    def __init__(self, zone_poly=config.WARNING_RANGE):
        self.zone_poly = zone_poly
        self.bg = cv2.createBackgroundSubtractorMOG2(history=200, varThreshold=32,
                                                     detectShadows=False)
        self.mask = None
        self.frame_idx = 0
        self.last_active = -10**9
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    def update(self, frame):
        """Trả về (có_chuyển_động, tỉ_lệ_điểm_ảnh_chuyển_động) trong phạm vi cảnh báo."""
        h, w = frame.shape[:2]
        if self.mask is None or self.mask.shape != (h, w):
            self.mask = polygon_mask(self.zone_poly, w, h)
            self.area = max(1, int(cv2.countNonZero(self.mask)))
        small = cv2.resize(frame, (w // 2, h // 2))
        fg = self.bg.apply(small)
        fg = cv2.resize(fg, (w, h), interpolation=cv2.INTER_NEAREST)
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, self.kernel)
        ratio = cv2.countNonZero(cv2.bitwise_and(fg, self.mask)) / self.area
        self.frame_idx += 1
        active = ratio > config.MOTION_RATIO_THR
        if active:
            self.last_active = self.frame_idx
        return active, ratio

    def should_run_yolo(self, active):
        """Cổng: chỉ chạy YOLO (nặng) khi có chuyển động, hoặc còn trong thời gian giữ."""
        return (self.frame_idx <= config.MOTION_WARMUP or active or
                self.frame_idx - self.last_active <= config.MOTION_HOLD)
