"""Tạo video demo tổng hợp: một chiếc xe buýt tiến từ xa vào điểm mù (dùng ảnh mẫu của Ultralytics).

Chỉ để kiểm thử pipeline khi chưa có video thật. Hãy thay bằng video dashcam/camera điểm mù thật.
"""
import argparse

import cv2
import numpy as np


def smooth(x):
    return x * x * (3 - 2 * x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs/demo.mp4")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--seconds", type=float, default=12)
    args = ap.parse_args()

    from ultralytics.utils import ASSETS
    obj = cv2.imread(str(ASSETS / "bus.jpg"))
    W, H = 960, 540
    n = int(args.fps * args.seconds)

    # nền: đường xám + vạch kẻ cố định (nền tĩnh để Service 1 chỉ thấy vật chuyển động)
    bg = np.full((H, W, 3), (95, 95, 95), np.uint8)
    cv2.rectangle(bg, (0, 0), (W, int(H * 0.3)), (190, 170, 140), -1)
    for x in range(0, W, 120):
        cv2.line(bg, (x, H), (W // 2 + (x - W // 2) // 4, int(H * 0.3)), (150, 150, 150), 2)
    rng = np.random.default_rng(0)
    bg = np.clip(bg.astype(int) + rng.integers(-3, 4, bg.shape), 0, 255).astype(np.uint8)

    wr = cv2.VideoWriter(args.out, cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (W, H))
    t_in, t_out = 2.0, args.seconds - 1.0
    for i in range(n):
        t = i / args.fps
        f = bg.copy()
        if t_in <= t <= t_out:
            s = smooth((t - t_in) / (t_out - t_in))
            oh = int((0.18 + 0.67 * s) * H)
            ow = int(oh * obj.shape[1] / obj.shape[0])
            cx = int((0.55 + 0.25 * s) * W)
            cy = int((0.45 + 0.30 * s) * H)
            patch = cv2.resize(obj, (ow, oh))
            x0, y0 = cx - ow // 2, cy - oh // 2
            xa, ya = max(0, x0), max(0, y0)
            xb, yb = min(W, x0 + ow), min(H, y0 + oh)
            if xb > xa and yb > ya:
                f[ya:yb, xa:xb] = patch[ya - y0:yb - y0, xa - x0:xb - x0]
        wr.write(f)
    wr.release()
    print(f"Đã tạo {args.out} ({n} khung, {args.fps} fps)")


if __name__ == "__main__":
    main()
