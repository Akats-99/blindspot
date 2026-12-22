"""Hình học hai cánh cảnh báo trái/phải (toạ độ ego, mét: +x phải, +y trước, gốc ở tâm xe).

Lấy từ hình vẽ "TRƯỚC" và "SAU" trong file yêu cầu. Hình vẽ không đúng tỉ lệ, nên:
  - Chiều DỌC (y): đo theo chiều dài xe trong hình (xe dài 180 px = 4.5 m, tức 40 px/m).
  - Chiều NGANG (x): nới mỗi cánh thành WING_W = 3.6 m (xấp xỉ một làn) để phủ được xe ở làn kề;
    nếu giữ đúng tỉ lệ hình (≈2 m) thì xe ở tâm làn kề sẽ nằm ngoài cánh. Chỉnh WING_W ở đây.

Mỗi cánh = tứ giác (đỉnh trong, đỉnh ngoài, đáy ngoài, đáy trong):
  inner_top : vị trí y nơi cánh bắt đầu sát thân xe
  outer_top : vị trí y của mép ngoài (cạnh trên vát chéo)
  bottom    : vị trí y của đáy (phía sau xe)
Cánh TRÁI dài hơn cánh PHẢI ở cả hai hình (phía người lái có điểm mù lớn hơn).
"""
import numpy as np

HALF_W = 0.95        # nửa bề rộng xe (m)
WING_W = 3.6         # bề ngang mỗi cánh (m)

#                    cánh trái                      cánh phải
#                  (inner_top, outer_top, bottom)
WINGS = {
    "front": {"left": (0.75, 1.50, -6.00), "right": (0.75, 2.00, -4.75)},   # hình "TRƯỚC": vát chéo về phía trước
    "rear":  {"left": (0.75, -1.75, -6.00), "right": (0.75, -0.50, -4.75)},  # hình "SAU": vát chéo về phía sau
}
VARIANTS = ("front", "rear", "merged")


def wing_polygon(variant, side):
    inner_top, outer_top, bottom = WINGS[variant][side]
    s = -1.0 if side == "left" else 1.0
    x_in, x_out = s * HALF_W, s * (HALF_W + WING_W)
    return [(x_in, inner_top), (x_out, outer_top), (x_out, bottom), (x_in, bottom)]


def wing_polys(variant, side):
    """Danh sách đa giác của một cánh. 'merged' = ghép cả hai hình: [vùng TRƯỚC, lõi SAU]."""
    if variant == "merged":
        return [wing_polygon("front", side), wing_polygon("rear", side)]
    return [wing_polygon(variant, side)]


def in_poly(x, y, poly):
    """Điểm (hoặc mảng điểm) có nằm trong đa giác LỒI không."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    pos = np.ones(np.broadcast(x, y).shape, bool)
    neg = pos.copy()
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        c = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        pos &= c >= 0
        neg &= c <= 0
    return pos | neg


def in_wing(x, y, side, variant="merged"):
    out = False
    for p in wing_polys(variant, side):
        out = out | in_poly(x, y, p)
    return out


def in_any_wing(x, y, variant="merged"):
    return in_wing(x, y, "left", variant) | in_wing(x, y, "right", variant)
