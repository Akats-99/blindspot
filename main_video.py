"""Chạy pipeline cảnh báo điểm mù trên video hoặc webcam.

Ví dụ:
    python main_video.py --source demo.mp4 --out outputs/result.mp4
    python main_video.py --source 0 --show            # webcam
"""
import argparse
import json
import statistics
import time
from pathlib import Path

import cv2

from blindspot import config
from blindspot.pipeline import BlindSpotPipeline


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="đường dẫn video hoặc số webcam (0)")
    ap.add_argument("--model", default=config.MODEL_PATH)
    ap.add_argument("--out", default="outputs/result.mp4")
    ap.add_argument("--show", action="store_true", help="hiển thị cửa sổ (cần màn hình)")
    ap.add_argument("--no-gate", action="store_true", help="luôn chạy YOLO, bỏ qua Service 1")
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--timings", default="outputs/timings.json",
                    help="ghi thời gian từng service để đưa vào mô phỏng")
    ap.add_argument("--events", default="outputs/events.json")
    ap.add_argument("--device", default=None, help="cpu / 0 (GPU)")
    args = ap.parse_args()

    src = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise SystemExit(f"Không mở được nguồn video: {args.source}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(args.out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    pipe = BlindSpotPipeline(w, h, args.model, use_gate=not args.no_gate, device=args.device)

    stages = {}
    levels = {}
    idx = 0
    t_start = time.time()
    while True:
        ok, frame = cap.read()
        if not ok or (args.max_frames and idx >= args.max_frames):
            break
        res = pipe.process(frame, idx / fps)
        for k, v in res["timings"].items():
            stages.setdefault(k, []).append(v)
        levels[res["level"]] = levels.get(res["level"], 0) + 1
        if res["event"]:
            print(f"[{res['event']['t']:6.2f}s] CANH BAO NGUY HIEM: {res['event']['detail']}")
        vis = pipe.draw(frame, res)
        writer.write(vis)
        if args.show:
            cv2.imshow("Canh bao diem mu", vis)
            if cv2.waitKey(1) & 0xFF == 27:
                break
        idx += 1
    cap.release(); writer.release()
    if args.show:
        cv2.destroyAllWindows()

    med = {k: round(statistics.median(v), 2) for k, v in stages.items()}
    p95 = {k: round(sorted(v)[int(0.95 * (len(v) - 1))], 2) for k, v in stages.items()}
    summary = {"frames": idx, "fps_source": fps, "levels": levels, "median_ms": med, "p95_ms": p95,
               "yolo_frames": len(stages.get("s2_yolo_ms", [])),
               "wall_s": round(time.time() - t_start, 1)}
    Path(args.timings).parent.mkdir(parents=True, exist_ok=True)
    Path(args.timings).write_text(json.dumps(summary, indent=2))
    Path(args.events).write_text(json.dumps(pipe.alerter.events, indent=2, ensure_ascii=False))
    print(json.dumps(summary, indent=2))
    print(f"Video kết quả: {args.out} | Sự kiện cảnh báo: {len(pipe.alerter.events)}")


if __name__ == "__main__":
    main()
