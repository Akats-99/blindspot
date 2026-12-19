"""Service 3: nhận diện đối tượng bằng cảm biến (radar đo bề rộng, bề cao).

LƯU Ý: đây là radar MÔ PHỎNG (không có phần cứng). Kích thước = kích thước thực điển hình
của lớp xe + nhiễu Gauss. Khi có radar thật, chỉ cần thay hàm `measure` bằng driver đọc dữ liệu.
"""
import random

from . import config


class SimulatedRadar:
    def __init__(self, noise=0.08, seed=0):
        self.noise = noise
        self.rng = random.Random(seed)

    def measure(self, tracks):
        out = {}
        for t in tracks:
            w0 = config.REAL_WIDTH_M.get(t.cls_name, config.DEFAULT_WIDTH_M)
            h0 = config.REAL_HEIGHT_M.get(t.cls_name, config.DEFAULT_HEIGHT_M)
            n = lambda: 1 + self.rng.gauss(0, self.noise)
            out[t.track_id] = {
                "width_m": w0 * n(), "height_m": h0 * n(),
                "dist_m": max(0.5, t.dist_m * (1 + self.rng.gauss(0, 0.03))),
            }
        return out


def size_group(width_m):
    return "nho" if width_m < 1.2 else ("vua" if width_m < 2.2 else "lon")


# Nhóm kích thước hợp lệ cho từng lớp (dùng để đối chiếu camera với radar)
EXPECTED_GROUPS = {
    "xe dap": {"nho"}, "xe may": {"nho"}, "o to": {"vua"},
    "xe buyt": {"lon"}, "xe tai": {"lon", "vua"}, "xe ba gac": {"nho", "vua"},
}
