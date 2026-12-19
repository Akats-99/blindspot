"""Hợp nhất kết quả camera (Service 2) và radar (Service 3), rồi ra mức cảnh báo cuối."""
from . import config
from .risk import DANGER, ORDER, WARNING
from .sensor import EXPECTED_GROUPS, size_group


def fuse(tracks, radar):
    for t in tracks:
        r = radar.get(t.track_id)
        if not r:
            continue
        grp = size_group(r["width_m"])
        confirmed = grp in EXPECTED_GROUPS.get(t.cls_name, {grp})
        t.radar = {**r, "group": grp, "confirmed": confirmed}
        # Radar xác nhận + rất gần + đang lại gần => nâng lên NGUY HIỂM
        if (confirmed and ORDER[t.level] >= ORDER[WARNING]
                and r["dist_m"] < config.DANGER_DIST_M
                and t.closing_ms > config.CLOSING_MIN_MS):
            t.level = DANGER
            t.reason = (t.reason + "; " if t.reason else "") + "radar xac nhan, rat gan"
    return tracks


def overall_level(tracks):
    best = "AN TOAN"
    for t in tracks:
        if ORDER[t.level] > ORDER[best]:
            best = t.level
    return best
