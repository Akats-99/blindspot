"""Sinh vật xung quanh (xe, người đi bộ, xe đỗ lề) cho CockpitWorld."""
from .world_base import *  # noqa: F401,F403


class SpawnMixin:
    def _init_objects(self):
        if self.park_side:
            for _ in range(TARGET_PARKED):
                self._spawn_parked(initial=True)
        while len(self.objs) < TARGET_OBJECTS:
            self._spawn(initial=True)

    def _spawn(self, initial=False):
        r, ve, ew, flow = self.rng, self.ego_speed, self.ego_wx, self.flow_v
        if r.random() < 0.28:
            return self._spawn_ped(initial)
        kind = r.choices(VEHICLE_KINDS, weights=[KINDS[k][2] for k in VEHICLE_KINDS])[0]
        lane_x = r.choice(LANES_W) - ew
        x, ux = lane_x, (r.uniform(-1.0, 1.0) if r.random() < 0.15 else 0.0)
        own_lane = abs(x) < 1.6
        if own_lane:
            if r.random() < 0.5:           # xe chậm hơn phía trước
                y, uy = r.uniform(15, 45), max(ve - r.uniform(1.5, 6), 2.0)
            else:                          # xe nhanh hơn từ phía sau, đang vượt
                y, uy = -r.uniform(15, 45), max(ve, flow) + r.uniform(1.5, 8)
        else:
            uy = flow + r.uniform(-6, 6)
            y = r.uniform(-30, 35) if initial else (-r.uniform(25, 45) if uy > ve else r.uniform(25, 45))
        if kind in ("xe may", "xe dap"):
            x += r.choice((-1.2, 1.2))
        o = Obj(kind, x, y, ux, uy)
        if initial and abs(o.x) < 2.5 and abs(o.y) < 6:     # đừng sinh đè lên xe mình
            o.y += 12 if o.y >= 0 else -12
        self.objs.append(o)

    def _spawn_ped(self, initial):
        r, ew = self.rng, self.ego_wx
        side = r.choice((-1, 1))
        y = r.uniform(-25, 40) if initial else r.choice((r.uniform(25, 45), -r.uniform(20, 40)))
        if r.random() < 0.55:      # đi dọc vỉa hè, có người bước ra phía lòng đường
            x = side * CURB - ew + side * r.uniform(0.6, 2.2)
            uy = r.choice((-1, 1)) * r.uniform(0.9, 1.5)
            ux = -side * r.uniform(0.3, 0.9) if r.random() < 0.35 else 0.0
        else:                      # băng qua đường
            x = side * (CURB + 0.8) - ew
            ux, uy = -side * r.uniform(0.9, 1.6), r.uniform(-0.3, 0.3)
        o = Obj("nguoi di bo", x, y, ux, uy)
        if abs(o.x) < 1.4 and abs(o.y) < 4:                # đừng sinh đè lên xe mình
            o.y += 8
        self.objs.append(o)

    def _spawn_parked(self, initial):
        """Xe đỗ/dừng sát lề (đứng yên); một số sẽ bất ngờ nhập làn khi xe mình tới gần."""
        r, ew, side = self.rng, self.ego_wx, self.park_side
        kind = r.choices(("o to", "xe may", "xe tai", "xe ba gac"), weights=(5, 3, 1, 1))[0]
        xw = side * PARK_X - side * r.uniform(-0.4, 0.6)   # có xe đỗ nhích vào phía lòng đường
        if self.scenario.startswith("ego") and initial:    # xe mình đang đỗ nối đuôi các xe khác
            y = r.choice((-1, 1)) * r.uniform(8, 16)
        else:
            y = r.uniform(-10, 50) if initial else r.uniform(30, 55)
        if any(o.parked and abs(o.y - y) < 7 for o in self.objs):
            y += 9
        o = Obj(kind, xw - ew, y, 0.0, 0.0)
        o.parked, o.side = True, side
        o.will_pull = (not self.scenario.startswith("ego")) and r.random() < 0.10
        self.objs.append(o)
