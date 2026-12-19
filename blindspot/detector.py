"""Service 2: nhận diện đối tượng bằng ảnh (YOLO + ByteTrack)."""
from dataclasses import dataclass

from . import config


@dataclass
class Detection:
    track_id: int
    cls_name: str
    conf: float
    bbox: tuple  # x1, y1, x2, y2 (pixel)


class YoloDetector:
    def __init__(self, model_path=config.MODEL_PATH, conf=config.CONF,
                 imgsz=config.IMGSZ, device=None, road=False):
        from ultralytics import YOLO
        self.model = YOLO(model_path)
        self.conf, self.imgsz, self.device = conf, imgsz, device
        names = self.model.names
        self.names = names
        # Model COCO gốc: lọc lớp phương tiện; model tự train: lấy hết các lớp
        if len(names) == 80:
            table = config.COCO_ROAD if road else config.COCO_VEHICLES   # road=True: thêm người đi bộ
            self.class_filter = list(table)
            self.rename = table
        else:
            self.class_filter = None
            self.rename = {int(k): str(v).replace("_", " ") for k, v in names.items()}

    def detect(self, frame, conf=None, imgsz=None, track=True):
        kw = dict(conf=conf or self.conf, imgsz=imgsz or self.imgsz, classes=self.class_filter,
                  verbose=False, device=self.device)
        if track:
            r = self.model.track(frame, persist=True, tracker="bytetrack.yaml", **kw)[0]
        else:                                   # ảnh tĩnh: không bám vết
            r = self.model.predict(frame, **kw)[0]
        out = []
        boxes = r.boxes
        if boxes is None or len(boxes) == 0:
            return out
        xyxy = boxes.xyxy.cpu().numpy()
        cls = boxes.cls.cpu().numpy().astype(int)
        conf = boxes.conf.cpu().numpy()
        ids = (boxes.id.cpu().numpy().astype(int) if boxes.id is not None
               else [-(k + 1) for k in range(len(cls))])
        for b, c, p, i in zip(xyxy, cls, conf, ids):
            out.append(Detection(int(i), self.rename.get(int(c), str(c)), float(p),
                                 tuple(float(v) for v in b)))
        return out

    def reset(self):
        """Gọi khi đổi video để xoá trạng thái tracker."""
        predictor = getattr(self.model, "predictor", None)
        if predictor is not None:
            predictor.trackers = []
            predictor.vid_path = [None] * len(getattr(predictor, "vid_path", [1]))
