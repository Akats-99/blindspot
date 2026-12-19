"""Cấu hình chung. Chỉnh các hằng số ở đây cho khớp camera/xe của bạn."""

# ---- Mô hình ----
MODEL_PATH = "yolov8n.pt"      # đổi thành runs/detect/train/weights/best.pt sau khi fine-tune
CONF = 0.35
IMGSZ = 640

# Model COCO (80 lớp) chỉ lọc các lớp phương tiện sau. Model tự train (<80 lớp) thì lấy hết.
COCO_VEHICLES = {1: "xe dap", 2: "o to", 3: "xe may", 5: "xe buyt", 7: "xe tai"}

# Chiều cao thực trung bình (m) để ước lượng khoảng cách theo mô hình lỗ kim: d = f*H/h_px
REAL_HEIGHT_M = {
    "xe dap": 1.1, "xe may": 1.2, "o to": 1.5, "xe buyt": 3.0, "xe tai": 3.0,
    "xe ba gac": 1.8,
}
DEFAULT_HEIGHT_M = 1.6
# Chiều rộng thực (m) dùng cho radar mô phỏng
REAL_WIDTH_M = {
    "xe dap": 0.6, "xe may": 0.8, "o to": 1.8, "xe buyt": 2.5, "xe tai": 2.5,
    "xe ba gac": 1.5,
}
DEFAULT_WIDTH_M = 1.8
FOCAL_RATIO = 0.9              # tiêu cự (pixel) ≈ FOCAL_RATIO * chiều rộng ảnh; cần hiệu chỉnh camera thật

# ---- Vùng (toạ độ chuẩn hoá 0..1, gốc trên-trái) ----
# Điểm mù: vùng sát thân xe. Phạm vi cảnh báo: vùng rộng hơn bao quanh điểm mù.
BLIND_SPOT = [(0.50, 0.55), (1.00, 0.40), (1.00, 1.00), (0.40, 1.00)]
WARNING_RANGE = [(0.30, 0.35), (1.00, 0.20), (1.00, 1.00), (0.15, 1.00)]
BLIND_MAX_DIST_M = 15.0        # chỉ coi là "trong điểm mù" nếu ước lượng cách xe không quá mức này
OVERLAP_IN_ZONE = 0.15         # tỉ lệ bbox nằm trong vùng để coi là "ở trong"

# ---- Service 1: phát hiện chuyển động ----
MOTION_RATIO_THR = 0.003       # tỉ lệ điểm ảnh chuyển động trong phạm vi cảnh báo
MOTION_WARMUP = 30             # số khung đầu luôn chạy YOLO (để nền ổn định)
MOTION_HOLD = 15               # giữ YOLO chạy thêm N khung sau khi hết chuyển động

# ---- Đánh giá rủi ro ----
HIST_WINDOW_S = 0.8
MOVING_FRAC_PER_S = 0.03       # tốc độ tâm bbox (theo bề rộng ảnh / giây) để coi là đang di chuyển
CLOSING_MIN_MS = 0.5           # m/s: coi là đang tiến lại gần
TTC_WARN_S = 3.0               # thời gian dự kiến va chạm để cảnh báo
DANGER_DIST_M = 6.0            # radar xác nhận + gần hơn mức này => nguy hiểm

# ---- Cảnh báo ----
DANGER_CONSEC_FRAMES = 3       # chống nhiễu: cần N khung liên tiếp
ALERT_COOLDOWN_S = 2.0
DEADLINE_S = 3.0               # tổng thời gian tối đa từ nhận tín hiệu đến cảnh báo

# ---- Buồng lái (cockpit) ----
# Thêm người đi bộ cho camera thực tế / buồng lái (COCO id 0)
COCO_ROAD = {0: "nguoi di bo", **COCO_VEHICLES}
REAL_HEIGHT_M["nguoi di bo"] = 1.7
REAL_WIDTH_M["nguoi di bo"] = 0.5
DISPLAY_VN = {
    "nguoi di bo": "Người đi bộ", "o to": "Ô tô", "xe may": "Xe máy", "xe dap": "Xe đạp",
    "xe buyt": "Xe buýt", "xe tai": "Xe tải", "xe ba gac": "Xe ba gác",
}
DIRECTIONS = ("front", "left", "right", "rear")
DIR_VN = {"front": "TRƯỚC", "left": "TRÁI", "right": "PHẢI", "rear": "SAU"}
RISK_DANGER = 0.70             # rủi ro lai >= ngưỡng này: NGUY HIỂM
RISK_WARN = 0.40               # >= ngưỡng này: CẢNH BÁO
TTC_HORIZON_S = 4.0            # TTC lớn hơn mức này coi như không đáng kể
