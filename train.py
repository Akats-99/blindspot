"""Fine-tune YOLO với dữ liệu tự gán nhãn (ví dụ thêm lớp "xe ba gac").

    python train.py --data data.yaml --epochs 50
Kết quả: runs/detect/train/weights/best.pt  -> đặt vào blindspot/config.py (MODEL_PATH)
"""
import argparse

from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="data.yaml")
ap.add_argument("--base", default="yolov8n.pt")
ap.add_argument("--epochs", type=int, default=50)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--device", default=None)
a = ap.parse_args()

YOLO(a.base).train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, device=a.device)
