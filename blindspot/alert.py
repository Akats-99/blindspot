"""Phát cảnh báo: chống nhiễu (cần N khung liên tiếp) và giãn cách giữa các lần báo."""
from . import config
from .risk import DANGER, SAFE, WARNING


class Alerter:
    def __init__(self):
        self.consec = 0
        self.last_alert_t = -1e9
        self.events = []

    def update(self, level, t, detail=""):
        self.consec = self.consec + 1 if level == DANGER else 0
        if self.consec >= config.DANGER_CONSEC_FRAMES and t - self.last_alert_t >= config.ALERT_COOLDOWN_S:
            self.last_alert_t = t
            ev = {"t": round(t, 2), "level": DANGER, "detail": detail}
            self.events.append(ev)
            print("\a", end="")   # tiếng bíp của terminal; thay bằng loa/còi/đèn trên xe thật
            return ev
        return None
