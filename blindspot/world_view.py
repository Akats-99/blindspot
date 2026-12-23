"""Dựng dữ liệu hiển thị (đường, cánh cảnh báo, snapshot) cho giao diện."""
from .world_base import *  # noqa: F401,F403


class ViewMixin:
    def road_view(self):
        ew = self.ego_wx
        return {"road_l": -ROAD_EDGE - ew, "road_r": ROAD_EDGE - ew, "curb_l": -CURB - ew, "curb_r": CURB - ew,
                "lane_lines": [-1.75 - ew, 1.75 - ew]}

    def wings_view(self):
        v = self.wing_variant()
        return {"variant": v, "left": [[list(p) for p in poly] for poly in zones.wing_polys(v, "left")],
                "right": [[list(p) for p in poly] for poly in zones.wing_polys(v, "right")]}

    def snapshot(self):
        env = self.env
        hidden_dirs = list(self.live)
        shown_state = {}                                    # id vật mô phỏng -> trạng thái hiển thị
        dirs = {}
        for d in config.DIRECTIONS:
            sh = self.shown[d]
            top, level = None, "AN TOAN"
            if d in self.live:
                items = [{"id": o["id"], "kind": o["cls"], "dist": o["dist"], "ttc": o["ttc"],
                          "risk": o["risk"], "level": o["level"], "closing": o["closing"]}
                         for o in self.live[d]["objs"]]
            else:
                items = sh["items"] if sh else []
            for it in items:
                if d not in self.live:
                    cur = shown_state.get(it["id"])
                    if cur is None or it["risk"] > cur["risk"]:
                        shown_state[it["id"]] = it
                if top is None or it["risk"] > top["risk"]:
                    top = it
            if top:
                level = top["level"]
            res = self.last_result[d] if d not in self.live else self.live[d].get("res")
            dirs[d] = {"level": level, "risk": top["risk"] if top else 0.0, "top": top,
                       "late": bool(sh and sh["late"]) and d not in self.live,
                       "result": _result_view(res, env), "live": d in self.live}

        objects = []
        for o in self.objs:
            if any(self.in_range(d, o.x, o.y) for d in hidden_dirs):
                continue
            st = shown_state.get(o.id)
            objects.append({"id": o.id, "kind": o.kind, "label": config.DISPLAY_VN[o.kind], "x": o.x, "y": o.y,
                            "w": o.w, "l": o.l, "risk": st["risk"] if st else 0.0,
                            "level": st["level"] if st else "AN TOAN", "dist": math.hypot(o.x, o.y),
                            "ttc": st["ttc"] if st else None, "live": False, "parked": o.parked})
        for d, v in self.live.items():
            for o in v["objs"]:
                objects.append({"id": f"L{d}{o['id']}", "kind": o["cls"], "label": config.DISPLAY_VN.get(o["cls"], o["cls"]),
                                "x": o["x"], "y": o["y"], "w": o["w"], "l": o["l"], "risk": o["risk"],
                                "level": o["level"], "dist": o["dist"], "ttc": o["ttc"], "live": True, "parked": False})

        best_d = max(config.DIRECTIONS, key=lambda d: (ORDER[dirs[d]["level"]], dirs[d]["risk"]))
        b = dirs[best_d]
        alert = {"dir": best_d, "dir_vn": config.DIR_VN[best_d], "level": b["level"], "risk": b["risk"],
                 "top": None, "result": b["result"]}
        if b["top"]:
            t = b["top"]
            alert["top"] = {"label": config.DISPLAY_VN.get(t["kind"], t["kind"]), "dist": t["dist"],
                            "ttc": t["ttc"], "risk": t["risk"], "parked": bool(t.get("parked"))}
        last = [r for r in self.last_result.values() if r]
        e2e = max(last, key=lambda r: r["t"])["e2e"] if last else 0.0
        return {"dirs": dirs, "objects": objects, "alert": alert, "road": self.road_view(),
                "wings": self.wings_view(), "scenario": self.scenario, "gear": self.gear,
                "wing_mode": self.wing_mode,
                "ego": {"speed_kmh": self.ego_speed * 3.6, "signal": self.signal,
                        "rsu": self.veh.nearest, "e2e": e2e, "active_dir": self.active_dir, "follow": self.follow}}


def _result_view(res, env):
    if not res:
        return None
    if res["early"]:
        return {"early": True, "e2e": res["e2e"], "s1_ms": res["s1_ms"]}
    pipe = res["s2"]["exec_ms"] + res["s2"]["load_ms"] + res["s4"]["exec_ms"]
    return {"early": False, "e2e": res["e2e"], "s1_ms": res["s1_ms"], "s2": res["s2"], "s3": res["s3"],
            "s4": res["s4"], "down_ms": res["down_ms"], "fusion_ms": res["fusion_ms"], "rsu": res["rsu"], "cloud": res.get("cloud", False),
            "pipeline_ms": pipe, "handover": res["handover"], "t": res["t"]}
