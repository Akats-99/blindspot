"""Nạp tham số đầu vào từ inputs/params.yaml (sửa file rồi bấm Reset là có hiệu lực)."""
from dataclasses import fields
from pathlib import Path

import yaml

from . import zones
from .rsu_env import EnvParams

PATH = Path(__file__).resolve().parent.parent / "inputs" / "params.yaml"
ENV_SECTIONS = ("rsu", "cloud", "tac_vu")


def load():
    """Trả về (cấu hình dict, danh sách cảnh báo). File lỗi/thiếu thì dùng mặc định, không làm sập server."""
    warns = []
    if not PATH.exists():
        return {}, [f"Không thấy {PATH.name}: dùng tham số mặc định trong code."]
    try:
        with open(PATH, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        if not isinstance(cfg, dict):
            raise ValueError("nội dung phải là các mục 'tên: giá trị'")
    except Exception as e:
        return {}, [f"Lỗi đọc inputs/params.yaml ({e}): dùng tham số mặc định."]
    return cfg, warns


def env_overrides(cfg, warns):
    """Gộp các mục rsu/cloud/tac_vu thành dict tham số cho EnvParams, kiểm tra tên và kiểu."""
    valid = {f.name: f for f in fields(EnvParams)}
    out = {}
    for sec in ENV_SECTIONS:
        for k, v in (cfg.get(sec) or {}).items():
            if k not in valid or k in ("n_vehicles", "speed_kmh", "rsu_spacing", "cloud_enabled", "load_ms"):
                warns.append(f"[{sec}] bỏ qua tham số lạ: {k}")
            elif isinstance(v, bool) or not isinstance(v, (int, float)):
                warns.append(f"[{sec}] {k} phải là số, bỏ qua")
            else:
                out[k] = type(valid[k].default)(v) if valid[k].default is not None else v
    return out


def apply_wings(cfg, warns):
    """Cập nhật hình dạng 2 cánh điểm mù trong zones.py."""
    c = cfg.get("canh") or {}
    try:
        zones.HALF_W = float(c.get("half_w", 0.95))
        zones.WING_W = float(c.get("wing_w", 3.6))
        for var in ("front", "rear"):
            for side in ("left", "right"):
                v = (c.get(var) or {}).get(side)
                if v is not None:
                    if len(v) != 3:
                        raise ValueError(f"{var}.{side} cần đúng 3 số")
                    zones.WINGS[var][side] = tuple(float(x) for x in v)
    except Exception as e:
        warns.append(f"[canh] lỗi ({e}): giữ hình cánh hiện tại")


def defaults(cfg):
    """Giá trị mặc định cho các ô trên giao diện."""
    m = cfg.get("mo_phong") or {}
    return {"n_vehicles": int(m.get("n_vehicles", 25)), "speed_kmh": float(m.get("speed_kmh", 50.0)),
            "rsu_spacing": float(m.get("rsu_spacing", 300.0)), "cloud": bool(m.get("cloud", True))}


def traffic(cfg):
    """Mặc định cho ô tô đứng yên và các phương tiện không kết nối (bảng cài đặt ở tab Bản đồ)."""
    m = cfg.get("mo_phong") or {}
    return {"stopped_pct": float(m.get("stopped_pct", 20)), "n_moto": int(m.get("n_moto", 8)),
            "n_bike": int(m.get("n_bike", 4)), "n_ped": int(m.get("n_ped", 6))}
