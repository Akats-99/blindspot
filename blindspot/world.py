"""Thế giới buồng lái (xem world_base.py cho mô tả, world_spawn.py: sinh vật, world_view.py: dữ liệu hiển thị)."""
from .world_base import *  # noqa: F401,F403
from .world_spawn import SpawnMixin
from .world_view import ViewMixin, _result_view  # noqa: F401


class CockpitWorld(SpawnMixin, ViewMixin):
    def __init__(self, env: RSUEnv, risk: HybridRisk, follow=0, seed=7, scenario="normal",
                 wing_mode="merged", gear=None):
        self.env, self.risk = env, risk
        self.rng = random.Random(seed)
        self.signal = 0                                   # -1 trái, 0 tắt, +1 phải
        self.active_dir = "front"
        self.scenario = scenario if scenario in SCENARIOS else "normal"
        sc = SCENARIOS[self.scenario]
        self.ego_wx, self.park_side = sc["ego_wx"], sc["park"]
        self.wing_mode = wing_mode if wing_mode in WING_MODES else "merged"
        self.cam_variant = "front"
        self.gear = gear if gear in GEARS else sc["gear"]
        self.base_speed = env.p.speed_kmh / 3.6
        self.flow_v = max(self.base_speed, 30 / 3.6)      # tốc độ dòng xe xung quanh
        self.set_follow(follow)
        self.objs = []
        self._init_objects()
        self.next_frame = {d: self.env.now + i * 0.125 for i, d in enumerate(config.DIRECTIONS)}
        self.pending = {d: [] for d in config.DIRECTIONS}
        self.shown = {d: None for d in config.DIRECTIONS}
        self.last_result = {d: None for d in config.DIRECTIONS}
        self.live = {}                                     # hướng -> {"until", "objs", "res"}

    # ------------------------------------------------------------------ điều khiển
    def set_follow(self, vid):
        vid = max(0, min(vid, len(self.env.vehicles) - 1))
        self.env.external_ids = {vid}
        self.follow = vid
        self.veh = self.env.vehicles[vid]
        self._apply_gear()

    def set_gear(self, g):
        if g in GEARS:
            self.gear = g
            self._apply_gear()

    def set_wing_mode(self, m):
        if m in WING_MODES:
            self.wing_mode = m

    def set_active_dir(self, d):
        if d in config.DIRECTIONS:
            self.active_dir = d
            if d == "front":
                self.cam_variant = "front"
            elif d == "rear":
                self.cam_variant = "rear"

    def _apply_gear(self):
        if self.gear == "D":
            self.veh.speed = self.base_speed
        elif self.gear == "R":
            self.veh.speed = -min(self.base_speed, 10 / 3.6)
        else:                                              # P, N
            self.veh.speed = 0.0

    def wing_variant(self):
        if self.wing_mode == "gear":
            return {"D": "front", "R": "rear"}.get(self.gear, "merged")
        if self.wing_mode == "camera":
            return self.cam_variant
        return "merged"

    def in_range(self, direction, x, y):
        """Phạm vi cảnh báo của từng camera (cổng của Service 1)."""
        if direction == "front":
            return abs(x) <= 5.0 and 0.0 < y <= 35.0
        if direction == "rear":
            return abs(x) <= 5.0 and -35.0 <= y < 0.0
        return bool(zones.in_wing(x, y, direction, self.wing_variant()))

    @property
    def ego_speed(self):
        return self.veh.speed

    # ------------------------------------------------------------------ sinh vật xung quanh
    # ------------------------------------------------------------------ rủi ro
    def _features(self, o):
        ve = self.ego_speed
        vx, vy = o.ux, o.uy - ve
        dist = max(0.1, math.hypot(o.x, o.y))
        closing = -(o.x * vx + o.y * vy) / dist
        ttc = dist / closing if closing > 0.3 else float("inf")
        toward = 1.0 if (self.signal * (1 if o.x > 0 else -1) > 0 and abs(o.x) > 1.0) else 0.0
        return dist, closing, ttc, toward

    def _make_report(self, direction):
        variant = self.wing_variant()
        items = []
        for o in self.objs:
            if not self.in_range(direction, o.x, o.y):
                continue
            dist, closing, ttc, toward = self._features(o)
            blind = bool(zones.in_any_wing(o.x, o.y, variant))
            s = self.risk.score(dist, closing, ttc, o.x, o.y, o.kind, self.ego_speed, toward, blind=blind)
            items.append({"id": o.id, "kind": o.kind, "dist": dist, "closing": closing,
                          "ttc": None if math.isinf(ttc) else ttc, "risk": s["risk"],
                          "mlp": s["mlp"], "level": s["level"], "parked": o.parked})
        return items

    # ------------------------------------------------------------------ mô phỏng
    def step(self):
        env = self.env
        env.step()
        dt, ve, ew, flow = env.p.dt, self.ego_speed, self.ego_wx, self.flow_v
        ego_in_lane = self.scenario in ("normal", "parked_left", "parked_right")
        for o in self.objs:
            if o.parked and o.will_pull and not o.pulling and 20 < o.y < 35 and ve > 3:
                o.pulling, o.ux, o.uy = True, -o.side * 1.6, max(2.5, 0.7 * ve)     # bất ngờ nhập làn ngay trước/bên cạnh xe mình
            if o.pulling:
                xw = o.x + ew
                if abs(xw) <= 3.55:                                  # đã vào làn, đi thẳng và tăng tốc
                    o.pulling, o.merged, o.parked, o.ux = False, True, False, 0.0
            if o.merged:
                o.uy = min(o.uy + 2.0 * dt, 0.8 * flow)
            if o.kind != "nguoi di bo" and not o.parked and not o.pulling:
                same_lane = ego_in_lane and abs(o.x) < 1.6
                if same_lane and 0 < o.y < 9 and o.uy < ve:
                    o.uy = ve                                        # xe phía trước giữ khoảng cách
                if same_lane and -12 < o.y < 0 and o.uy > ve and o.ux == 0.0:
                    o.ux = self.rng.choice((-1.8, 1.8))              # xe phía sau chuyển làn để vượt
                lane_rel = [l - ew for l in LANES_W]
                if o.ux != 0.0 and any(abs(o.x - c) < 0.2 for c in lane_rel if abs(c) > 1.6 or not ego_in_lane) \
                        and not (same_lane and -12 < o.y < 0):
                    o.ux = 0.0                                       # đã vào làn kề, đi thẳng
            o.x += o.ux * dt
            o.y += (o.uy - ve) * dt
        self.objs = [o for o in self.objs if abs(o.y) <= 60 and abs(o.x) <= 19]
        if self.park_side:
            n_parked = sum(1 for o in self.objs if o.parked)
            if n_parked < TARGET_PARKED and self.rng.random() < 0.5:
                self._spawn_parked(initial=False)
        while len(self.objs) < TARGET_OBJECTS + (TARGET_PARKED if self.park_side else 0):
            self._spawn()

        now_wall = time.monotonic()
        self.live = {d: v for d, v in self.live.items() if v["until"] > now_wall}
        for d in config.DIRECTIONS:
            if env.now >= self.next_frame[d]:
                self.next_frame[d] += FRAME_PERIOD
                if d in self.live:                          # hướng này đang dùng camera thật
                    continue
                items = self._make_report(d)
                res = env.process_frame(self.veh, d, bool(items))
                self.last_result[d] = res
                self.pending[d].append({"ready": env.now + res["e2e"], "items": items, "res": res,
                                        "late": res["e2e"] > env.p.deadline})
            ready = [p for p in self.pending[d] if p["ready"] <= env.now]
            if ready:
                self.shown[d] = ready[-1]
                self.pending[d] = [p for p in self.pending[d] if p["ready"] > env.now]

    # ------------------------------------------------------------------
    def inject_live(self, direction, dets, res=None):
        """dets: list dict {id, cls, conf, lat, fwd, dist, closing, ttc, risk, mlp, level, bbox, pos}"""
        objs = []
        for d in dets:
            x, y = cam_to_ego(direction, d["lat"], d["fwd"])
            w, l = KINDS.get(d["cls"], (1.0, 2.0, 0))[:2]
            objs.append({**d, "x": x, "y": y, "w": w, "l": l})
        self.live[direction] = {"until": time.monotonic() + LIVE_TTL_S, "objs": objs, "res": res}

    # ------------------------------------------------------------------
