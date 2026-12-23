"""Thế giới buồng lái nhìn từ trên xuống: xe của bạn + các vật xung quanh + 4 camera (trước/trái/phải/sau).

Hệ toạ độ ego (m): +x sang phải, +y về phía trước, gốc ở tâm xe.
Mỗi 0.5 s mỗi camera tạo một khung hình:
  - Service 1 (early-exit): không có vật trong phạm vi cảnh báo => không gửi lên RSU.
  - Ngược lại khung hình đi qua DAG S2||S3 -> S4 trên các RSU (xem rsu_env.py); kết quả cảnh báo chỉ
    hiện sau độ trễ E2E mô phỏng (trễ quá hạn chót thì đánh dấu muộn).
Camera thực tế (webcam/ảnh) có thể "tiêm" đối tượng thật vào thế giới qua `inject_live`.

Hai cánh trái/phải: hình dạng lấy từ zones.py, chọn theo 3 chế độ (wing_mode):
  gear    : số D dùng hình TRƯỚC, số R dùng hình SAU, P/N dùng vùng ghép
  camera  : camera Trước chọn hình TRƯỚC, camera Sau chọn hình SAU (trái/phải giữ lựa chọn gần nhất)
  merged  : luôn ghép cả hai hình (vùng TRƯỚC + lõi SAU)

Tình huống (scenario) có xe dừng sát lề, đường 3 làn (tâm -3.5, 0, +3.5) + dải đỗ xe ngoài cùng (tâm ±7.0):
  normal       : xe mình ở làn giữa
  ego_left     : xe MÌNH dừng sát lề trái (số P), xe khác chạy qua bên cạnh, người đi bộ trên vỉa hè
  ego_right    : xe MÌNH dừng sát lề phải
  parked_left  : xe KHÁC đỗ ở lề trái, xe mình chạy qua (một số xe đỗ bất ngờ nhập làn)
  parked_right : xe KHÁC đỗ ở lề phải
"""
import math
import random
import time

from . import config, zones
from .risk_mlp import HybridRisk
from .rsu_env import RSUEnv

# loại: (rộng, dài, trọng số sinh ngẫu nhiên)
KINDS = {
    "nguoi di bo": (0.5, 0.5, 3), "xe may": (0.8, 2.0, 3), "xe dap": (0.6, 1.8, 2),
    "o to": (1.9, 4.5, 5), "xe ba gac": (1.6, 3.0, 1), "xe tai": (2.5, 8.0, 1),
}
VEHICLE_KINDS = [k for k in KINDS if k != "nguoi di bo"]
LANES_W = (-3.5, 0.0, 3.5)       # tâm 3 làn, toạ độ đường (x_w)
ROAD_EDGE, PARK_X, CURB = 5.25, 7.0, 8.75
SCENARIOS = {
    "normal":       {"label": "Đường 3 làn (xe mình ở làn giữa)", "ego_wx": 0.0, "gear": "D", "park": 0},
    "ego_left":     {"label": "Xe mình dừng sát lề TRÁI", "ego_wx": -PARK_X, "gear": "P", "park": -1},
    "ego_right":    {"label": "Xe mình dừng sát lề PHẢI", "ego_wx": PARK_X, "gear": "P", "park": 1},
    "parked_left":  {"label": "Xe khác đỗ ở lề TRÁI, xe mình chạy qua", "ego_wx": -3.5, "gear": "D", "park": -1},
    "parked_right": {"label": "Xe khác đỗ ở lề PHẢI, xe mình chạy qua", "ego_wx": 3.5, "gear": "D", "park": 1},
}
GEARS = ("P", "R", "N", "D")
WING_MODES = ("gear", "camera", "merged")
FRAME_PERIOD = 0.5
TARGET_OBJECTS = 9
TARGET_PARKED = 3
LIVE_TTL_S = 2.0
ORDER = {"AN TOAN": 0, "CANH BAO": 1, "NGUY HIEM": 2}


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
        self.parked = False      # đang đỗ/dừng sát lề
        self.will_pull = False   # sẽ bất ngờ nhập làn khi xe mình tới gần
        self.pulling = False
        self.merged = False
        self.side = 0            # -1 lề trái, +1 lề phải (xe đỗ)
