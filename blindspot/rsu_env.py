"""Môi trường Edge–Cloud với các RSU (trạm biên ven đường) và xe di chuyển (xử lý rời rạc theo thời gian).

Mỗi khung hình camera là một DAG:
    S1 (trên xe, early-exit) --> [ S2 YOLO  ||  S3 radar ] --> S4 (rủi ro lai TTC+MLP) --> cảnh báo
- S1 thấy không có đối tượng trong phạm vi cảnh báo  => thoát sớm, KHÔNG gửi lên RSU.
- S2, S3 được chính sách (DQN / heuristic) gán cho RSU; S4 chạy cùng RSU với S2.
- Mỗi RSU có `cores` lõi, hàng đợi FIFO và cache service (LRU). Thiếu service trong cache => phải nạp (chậm).
- Xe chạy dọc đường; đổi RSU gần nhất => handover (cộng độ trễ tái kết nối).

Lập lịch theo kiểu giải tích (tính thời điểm bắt đầu/kết thúc ngay lúc gán), nhanh và đủ cho mô phỏng.
Giả định: cache cập nhật ngay lúc gán (hơi lạc quan khi nhiều task đến cùng lúc).

Tầng CLOUD (tuỳ chọn, `cloud_enabled`), ba vai trò:
  1. Nhận việc tràn: là ứng viên thứ K_CAND+1 trong hành động của chính sách; nhiều lõi và nhanh hơn
     nhưng phải đi qua đường truyền WAN (thêm độ trễ + băng thông hữu hạn), và bị tính một khoản "chi phí" nhỏ.
  2. Phân phát tài nguyên: mỗi `orch_period` giây, Cloud cấp thêm lõi (từ một kho `cloud_pool` lõi) cho RSU đang
     có hàng đợi dài, thu hồi khi RSU rảnh.
  3. Kho model: RSU thiếu model trong cache phải tải từ Cloud (thêm 2 lượt WAN); Cloud cũng chủ động đẩy
     model đang được yêu cầu nhiều xuống cache RSU thay vì để RSU tự đổi theo LRU.
Các tham số mạng/server là GIẢ ĐỊNH, không đo từ mạng thật.
"""
import math
import random
from collections import OrderedDict, deque
from dataclasses import dataclass, field

import numpy as np

SERVICES = ("yolo", "radar")      # service nặng cần cache trên RSU; S4 (MLP nhỏ) luôn sẵn sàng
TASK_SERVICE = {"S2": "yolo", "S3": "radar", "S4": "risk"}
K_CAND = 5                  # số RSU ứng viên (gần nhất) mà chính sách được chọn
N_FEAT = 7                  # số đặc trưng cho mỗi ứng viên
N_ACT = K_CAND + 1          # K_CAND RSU gần nhất + Cloud (ô cuối)
STATE_DIM = N_ACT * N_FEAT + 2


@dataclass
class EnvParams:
    n_vehicles: int = 25
    speed_kmh: float = 50.0
    rsu_spacing: float = 300.0
    cores: int = 2
    cache_cap: int = 2                 # 2 = cache đủ (yolo+radar); 1 = chỉ cache được một service
    deadline: float = 3.0
    yolo_ms: float = 90.0
    radar_ms: float = 25.0
    risk_ms: float = 8.0
    s1_ms: float = 4.0
    fusion_ms: float = 2.0
    frame_kb: float = 120.0
    small_kb: float = 4.0
    uplink_mbps: float = 20.0
    access_ms: float = 8.0
    hop_ms: float = 6.0
    handover_ms: float = 30.0
    offload_hz: float = 2.0
    hotspot: float = 0.6
    early_exit_p: float = 0.3      # xác suất khung của xe nền thoát sớm
    busy_queue: int = 3
    timeout_s: float = 5.0         # RSU quá tải: chờ lâu hơn mức này thì yêu cầu bị bỏ (xe tự hết hạn)
    dt: float = 0.1
    load_ms: dict = field(default_factory=lambda: {"yolo": 1500.0, "radar": 200.0})
    # ---- Cloud (các số này là GIẢ ĐỊNH, không đo từ mạng thật) ----
    cloud_enabled: bool = True
    cloud_cores: int = 6
    cloud_speed: float = 3.0           # Cloud chạy nhanh gấp ~3 lần RSU trung bình
    wan_ms: float = 60.0               # độ trễ một chiều RSU <-> Cloud
    wan_mbps: float = 50.0             # băng thông backhaul lên Cloud
    cloud_cost: float = 0.05           # phạt nhỏ mỗi task lên Cloud (chi phí băng thông/tiền), dùng trong reward
    cloud_pool: int = 6                # số lõi Cloud có thể cấp thêm cho các RSU cùng lúc
    max_extra: int = 2                 # mỗi RSU được cấp thêm tối đa bấy nhiêu lõi
    grant_q: int = 3                   # hàng đợi >= ngưỡng này thì được cấp thêm lõi
    orch_period: float = 1.0           # chu kỳ điều phối của Cloud (s)


class RSU:
    def __init__(self, idx, x, p: EnvParams, speed, cache):
        self.idx, self.x, self.p, self.speed = idx, x, p, speed
        self.core_free = [0.0] * p.cores
        self.jobs = []                                   # (bắt đầu, kết thúc)
        self.cache = OrderedDict((s, True) for s in cache)
        self.served = 0
        self.misses = 0
        self.resp = deque(maxlen=100)                    # thời gian trả về (E2E, s) của các khung do nút này kết luận
        self.extra = 0                                   # số lõi Cloud đang cấp thêm
        self.demand = {s: 0.0 for s in SERVICES}         # nhu cầu service gần đây (Cloud dùng để đẩy model)

    @property
    def name(self):
        return f"S{self.idx}"

    def prune(self, now):
        self.jobs = [j for j in self.jobs if j[1] > now]

    def queue_len(self, now):
        return sum(1 for s, _ in self.jobs if s > now)

    def busy(self, now):
        return sum(1 for s, f in self.jobs if s <= now < f)

    def wait_s(self, now):
        return max(0.0, min(self.core_free) - now)

    def exec_s(self, service, override=None):
        if override is not None:
            return override
        base = {"yolo": self.p.yolo_ms, "radar": self.p.radar_ms, "risk": self.p.risk_ms}[service]
        return base / 1000.0 / self.speed

    def has(self, service):
        return service == "risk" or service in self.cache

    def schedule(self, arrive, service, exec_override=None):
        """Trả về (bắt đầu_chạy, kết_thúc, thời_gian_nạp_s, hàng_chờ_s, thời_gian_chạy_s)."""
        i = min(range(len(self.core_free)), key=self.core_free.__getitem__)
        start = max(arrive, self.core_free[i])
        wait = start - arrive
        load = 0.0
        if service == "risk":
            pass                                      # MLP nhỏ, không cần nạp/cache
        elif service not in self.cache:
            load = self.p.load_ms[service] / 1000.0
            if self.p.cloud_enabled:
                load += 2 * self.p.wan_ms / 1000.0       # tải model từ kho Cloud: thêm 2 lượt WAN
            self.misses += 1
            self.cache[service] = True
            while len(self.cache) > self.p.cache_cap:
                self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(service)
        ex = self.exec_s(service, exec_override)
        finish = start + load + ex
        self.core_free[i] = finish
        self.jobs.append((start, finish))
        self.served += 1
        return start, finish, load, wait, ex


class Cloud(RSU):
    """Máy chủ Cloud: nhiều lõi, nhanh, luôn có mọi model, nhưng xa (WAN)."""

    def __init__(self, p: EnvParams):
        super().__init__(-1, 0.0, p, p.cloud_speed, ())
        self.core_free = [0.0] * p.cloud_cores
        self.pool = p.cloud_pool          # lõi còn có thể cấp cho RSU
        self.grants = 0
        self.pushes = 0

    @property
    def name(self):
        return "Cloud"

    def has(self, service):
        return True

    def schedule(self, arrive, service, exec_override=None):
        i = min(range(len(self.core_free)), key=self.core_free.__getitem__)
        start = max(arrive, self.core_free[i])
        ex = self.exec_s(service, exec_override)
        finish = start + ex
        self.core_free[i] = finish
        self.jobs.append((start, finish))
        self.served += 1
        return start, finish, 0.0, start - arrive, ex


class Vehicle:
    def __init__(self, vid, x, speed, phase=0.0):
        self.id, self.x, self.speed = vid, x, speed
        self.nearest = -1
        self.pending_ho = False
        self.next_req = phase
        self.last_rsu = -1
        self.base_speed = speed
        self.stopped = False


# ------------------------------ Chính sách heuristic ------------------------------
class Policy:
    name = "base"

    def select(self, env, veh, task, cands, t):      # cands: list[(RSU, hops)]
        raise NotImplementedError

    def feedback(self, env, reward):
        pass


class NearestPolicy(Policy):
    name = "nearest"

    def select(self, env, veh, task, cands, t):
        return 0


class NearestBusyPolicy(Policy):
    name = "nearest_busy"

    def select(self, env, veh, task, cands, t):
        for i, (r, _) in enumerate(cands):
            if r.queue_len(t) < env.p.busy_queue:
                return i
        return min(range(len(cands)), key=lambda i: cands[i][0].queue_len(t) + cands[i][0].busy(t))


class ECTPolicy(Policy):
    name = "ect"

    def select(self, env, veh, task, cands, t):
        svc = TASK_SERVICE[task]

        def est(i):
            r, h = cands[i]
            miss = 0.0 if r.has(svc) else env.miss_s(svc)
            return env.path_s(r, h) + miss + r.wait_s(t) + r.exec_s(svc)
        return min(range(len(cands)), key=est)


class RandomPolicy(Policy):
    name = "random"

    def __init__(self, seed=0):
        self.rng = random.Random(seed)

    def select(self, env, veh, task, cands, t):
        return self.rng.randrange(len(cands))


HEURISTICS = {"nearest": NearestPolicy, "nearest_busy": NearestBusyPolicy,
              "ect": ECTPolicy, "random": RandomPolicy}


# ----------------------------------- Môi trường -----------------------------------
class RSUEnv:
    def __init__(self, p: EnvParams = None, seed=1, policy: Policy = None, external_ids=()):
        self.p = p or EnvParams()
        self.rng = random.Random(seed)
        self.policy = policy or ECTPolicy()
        self.external_ids = set(external_ids)      # xe có khung hình do bên ngoài (buồng lái) điều khiển
        n = max(4, min(12, int(3000 // self.p.rsu_spacing)))
        self.n_rsu = n
        self.L = n * self.p.rsu_spacing
        self.K = min(K_CAND, n)
        self.rsus = []
        for i in range(n):
            cache = self.rng.sample(SERVICES, k=min(self.p.cache_cap, len(SERVICES)))
            self.rsus.append(RSU(i, (i + 0.5) * self.p.rsu_spacing, self.p, self.rng.uniform(0.8, 1.4), cache))
        v0 = self.p.speed_kmh / 3.6
        hot_x = self.L * 0.4
        self.vehicles = []
        for vid in range(self.p.n_vehicles):
            hot = vid == 0 or self.rng.random() < self.p.hotspot
            x = (self.rng.gauss(hot_x, 70) if hot else self.rng.uniform(0, self.L)) % self.L
            sp = v0 if vid == 0 else v0 * self.rng.uniform(0.92, 1.08)
            v = Vehicle(vid, x, sp, self.rng.random() * 0.5)
            v.nearest = self._nearest(x)
            self.vehicles.append(v)
        # giao thông bổ sung (chỉ để mô phỏng/hiển thị). Dùng rng riêng để không làm lệch kết quả khi = 0.
        self._traffic_rng = random.Random(seed + 991)
        self._stop_rank = {v.id: self._traffic_rng.random() for v in self.vehicles}
        self.stopped_pct = 0.0
        self.others = []                         # xe máy / xe đạp / người đi bộ: KHÔNG kết nối RSU
        self.now = 0.0
        self.handovers = 0
        self.frames = 0
        self.recent = deque(maxlen=600)          # (e2e, ok, early)
        self.history = deque(maxlen=200)         # (t, e2e, vid, dir, early)
        self.links = deque(maxlen=80)            # (t, vid, rsu_idx) để vẽ bản đồ
        self.forwarded = 0
        self.tasks = 0
        self.dropped = 0
        self.cloud = Cloud(self.p) if self.p.cloud_enabled else None
        self.cloud_tasks = 0
        self.on_record = None                    # hàm ghi log, được gọi cho từng khung hình
        self.next_orch = 0.0
        self.events = deque(maxlen=60)           # (t, "grant"|"revoke"|"push", rsu_idx) để vẽ bản đồ

    # ------------------------------------------------------------------
    def miss_s(self, svc):
        extra = 2 * self.p.wan_ms / 1000.0 if self.p.cloud_enabled else 0.0
        return self.p.load_ms[svc] / 1000.0 + extra

    def path_s(self, node, hops):
        """Độ trễ mạng từ RSU gần xe nhất tới nút xử lý (RSU kề hoặc Cloud)."""
        if node is self.cloud:
            return self.p.wan_ms / 1000.0
        return hops * self.p.hop_ms / 1000.0

    # ------------------------------------------------------------------
    def _ring(self, a, b):
        d = abs(a - b) % self.L
        return min(d, self.L - d)

    def _nearest(self, x):
        return min(range(self.n_rsu), key=lambda i: self._ring(self.rsus[i].x, x))

    def _hops(self, i, j):
        d = abs(i - j)
        return min(d, self.n_rsu - d)

    def candidates(self, veh):
        order = sorted(self.rsus, key=lambda r: self._ring(r.x, veh.x))[: self.K]
        near = order[0].idx
        out = [(r, self._hops(r.idx, near)) for r in order]
        if self.cloud is not None:
            out.append((self.cloud, 0))
        return out

    def features(self, veh, task, cands, t):
        svc = TASK_SERVICE[task]
        f = np.zeros(STATE_DIM, np.float32)
        mask = np.zeros(N_ACT, np.float32)
        for k, (r, h) in enumerate(cands):
            slot = N_ACT - 1 if r is self.cloud else k          # Cloud luôn ở ô cuối
            b = slot * N_FEAT
            f[b:b + N_FEAT] = (slot / (N_ACT - 2), self.path_s(r, h) * 1000.0 / 100.0, r.queue_len(t) / 6.0,
                               r.busy(t) / max(1, len(r.core_free)), 1.0 if r.has(svc) else 0.0,
                               r.speed - 1.0, min(r.wait_s(t), 3.0) / 1.0)
            mask[slot] = 1.0
        f[-2] = 1.0 if task == "S2" else 0.0
        f[-1] = 1.0 if task == "S3" else 0.0
        return f, mask

    # ------------------------------------------------------------------
    OTHER_KINDS = {"moto": 35.0, "bike": 15.0, "ped": 4.5}      # tốc độ trung bình (km/h)

    def set_traffic(self, stopped_pct=None, n_moto=None, n_bike=None, n_ped=None):
        """Đổi ngay (không cần reset): tỉ lệ ô tô đứng yên và số xe máy / xe đạp / người đi bộ."""
        if stopped_pct is not None:
            self.stopped_pct = max(0.0, min(100.0, float(stopped_pct)))
            cars = sorted((v for v in self.vehicles if v.id != 0), key=lambda v: self._stop_rank[v.id])
            n_stop = round(len(cars) * self.stopped_pct / 100.0)      # xe #0 (đang theo dõi) luôn chạy
            for i, v in enumerate(cars):
                v.stopped = i < n_stop
                v.speed = 0.0 if v.stopped else v.base_speed
        rng = self._traffic_rng
        for kind, n in (("moto", n_moto), ("bike", n_bike), ("ped", n_ped)):
            if n is None:
                continue
            n = max(0, min(60, int(n)))
            have = [o for o in self.others if o["kind"] == kind]
            for o in have[n:]:
                self.others.remove(o)
            for _ in range(n - len(have)):
                v = self.OTHER_KINDS[kind] / 3.6 * rng.uniform(0.8, 1.2)
                if kind == "ped" and rng.random() < 0.5:
                    v = -v                                             # người đi bộ đi cả hai chiều
                self.others.append({"kind": kind, "x": rng.uniform(0, self.L), "speed": v})

    def step(self):
        p = self.p
        self.now += p.dt
        for o in self.others:
            o["x"] = (o["x"] + o["speed"] * p.dt) % self.L
        for v in self.vehicles:
            v.x = (v.x + v.speed * p.dt) % self.L
            nn_ = self._nearest(v.x)
            if nn_ != v.nearest:
                v.nearest = nn_
                v.pending_ho = True
                self.handovers += 1
        for r in self.rsus:
            r.prune(self.now)
        if self.cloud is not None and self.now >= self.next_orch:
            self._orchestrate()
        for v in self.vehicles:
            if v.id in self.external_ids:
                continue
            while self.now >= v.next_req:
                v.next_req += 1.0 / p.offload_hz
                self.process_frame(v, None, self.rng.random() > p.early_exit_p)

    def _orchestrate(self):
        """Cloud phân phát tài nguyên: cấp/thu hồi lõi và đẩy model xuống cache RSU."""
        p, now, c = self.p, self.now, self.cloud
        self.next_orch = now + p.orch_period
        c.prune(now)
        for r in self.rsus:
            q = r.queue_len(now)
            if q >= p.grant_q and c.pool > 0 and r.extra < p.max_extra:
                r.core_free.append(now)
                r.extra += 1
                c.pool -= 1
                c.grants += 1
                self.events.append((now, "grant", r.idx))
            elif q == 0 and r.extra > 0:
                idle = [i for i, t in enumerate(r.core_free) if t <= now]
                if idle:
                    r.core_free.pop(idle[-1])
                    r.extra -= 1
                    c.pool += 1
                    self.events.append((now, "revoke", r.idx))
            # kho model: giữ trong cache những service được yêu cầu nhiều nhất
            want = sorted((s for s in SERVICES if r.demand[s] >= 2.0), key=lambda s: -r.demand[s])[: p.cache_cap]
            for svc in want:
                if svc in r.cache:
                    continue
                while len(r.cache) >= p.cache_cap:
                    victim = min(r.cache, key=lambda s: r.demand[s])
                    del r.cache[victim]
                r.cache[svc] = True
                i = min(range(len(r.core_free)), key=r.core_free.__getitem__)
                r.core_free[i] = max(now, r.core_free[i]) + p.load_ms[svc] / 1000.0   # nạp model chiếm một lõi
                c.pushes += 1
                self.events.append((now, "push", r.idx))
            for s_ in SERVICES:
                r.demand[s_] *= 0.5

    def _offload(self, veh, task, t_send, size_kb, near_cands, exec_override=None):
        p = self.p
        cands = near_cands
        idx = self.policy.select(self, veh, task, cands, t_send)
        if idx >= K_CAND:                              # ô hành động cuối = Cloud
            idx = len(cands) - 1
        idx = max(0, min(idx, len(cands) - 1))
        node, hops = cands[idx]
        is_cloud = node is self.cloud and self.cloud is not None
        gateway = cands[0][0]                          # RSU gần xe nhất (chuyển tiếp lên Cloud)
        svc = TASK_SERVICE[task]
        if is_cloud:
            up = (p.access_ms / 1000 + size_kb * 8 / 1000 / p.uplink_mbps
                  + p.wan_ms / 1000 + size_kb * 8 / 1000 / p.wan_mbps)
            shown_rsu, shown_hops = gateway.idx, 0
        else:
            up = (p.access_ms / 1000 + size_kb * 8 / 1000 / p.uplink_mbps + hops * p.hop_ms / 1000)
            shown_rsu, shown_hops = node.idx, hops
            node.demand[svc] += 1.0
        ho = 0.0
        if veh.pending_ho and task == "S2":
            ho = p.handover_ms / 1000
            veh.pending_ho = False
        arrive = t_send + up + ho
        self.tasks += 1
        link_id = -1 if is_cloud else node.idx
        if node.wait_s(arrive) > p.timeout_s:           # nút quá tải: bỏ yêu cầu, xe hết hạn chờ
            self.dropped += 1
            lat = p.timeout_s
            self.policy.feedback(self, -min(lat, 5.0) - 1.0)
            self.links.append((self.now, veh.id, link_id))
            return {"rsu": shown_rsu, "cloud": is_cloud, "hops": shown_hops, "net_ms": (up + ho) * 1000,
                    "wait_ms": lat * 1000, "load_ms": 0.0, "exec_ms": 0.0, "finish": t_send + lat,
                    "handover": ho > 0, "cached": node.has(svc), "dropped": True}
        start, finish, load, wait, ex = node.schedule(arrive, svc, exec_override)
        if is_cloud:
            self.cloud_tasks += 1
        else:
            self.forwarded += 1 if hops > 0 else 0
        lat = finish - t_send
        reward = -min(lat, 5.0) - (1.0 if lat > p.deadline else 0.0) - (p.cloud_cost if is_cloud else 0.0)
        self.policy.feedback(self, reward)
        self.links.append((self.now, veh.id, link_id))
        return {"rsu": shown_rsu, "cloud": is_cloud, "hops": shown_hops, "net_ms": (up + ho) * 1000,
                "wait_ms": wait * 1000, "load_ms": load * 1000, "exec_ms": ex * 1000, "finish": finish,
                "handover": ho > 0, "cached": load == 0.0}

    def process_frame(self, veh, direction, has_obj, exec_override=None):
        """Xử lý một khung hình của xe `veh`. Trả về dict mô tả DAG và độ trễ."""
        p, now = self.p, self.now
        self.frames += 1
        s1 = p.s1_ms / 1000
        if not has_obj:
            res = {"early": True, "e2e": s1, "s1_ms": p.s1_ms, "dir": direction, "vid": veh.id, "t": now}
            self._record(res)
            return res
        t_send = now + s1
        cands = self.candidates(veh)
        r2 = self._offload(veh, "S2", t_send, p.frame_kb, cands,
                           None if exec_override is None else exec_override.get("yolo"))
        r3 = self._offload(veh, "S3", t_send, p.small_kb, cands,
                           None if exec_override is None else exec_override.get("radar"))
        rsu2 = self.cloud if r2["cloud"] else self.rsus[r2["rsu"]]
        if r2["cloud"] and r3["cloud"]:
            hop23 = 0.0
        elif r2["cloud"] != r3["cloud"]:
            hop23 = p.wan_ms / 1000
        else:
            hop23 = self._hops(r3["rsu"], r2["rsu"]) * p.hop_ms / 1000
        arrive4 = max(r2["finish"], r3["finish"] + hop23)
        st4, fin4, load4, wait4, ex4 = rsu2.schedule(
            arrive4, "risk", None if exec_override is None else exec_override.get("risk"))
        down = p.access_ms / 1000 + (p.wan_ms / 1000 if r2["cloud"] else r2["hops"] * p.hop_ms / 1000)
        done = fin4 + down + p.fusion_ms / 1000
        e2e = done - now
        res = {"early": False, "dir": direction, "vid": veh.id, "t": now, "e2e": e2e,
               "s1_ms": p.s1_ms, "s2": r2, "s3": r3,
               "s4": {"rsu": r2["rsu"], "cloud": r2["cloud"], "wait_ms": (st4 - arrive4) * 1000, "load_ms": load4 * 1000,
                      "exec_ms": ex4 * 1000, "finish": fin4},
               "down_ms": down * 1000, "fusion_ms": p.fusion_ms, "rsu": r2["rsu"], "cloud": r2["cloud"],
               "handover": r2["handover"]}
        rsu2.resp.append(e2e)
        self._record(res)
        return res

    def _record(self, res):
        ok = res["e2e"] <= self.p.deadline
        self.recent.append((res["e2e"], ok, res["early"]))
        self.history.append((self.now, res["e2e"], res["vid"], res["dir"], res["early"]))
        if self.on_record is not None:
            self.on_record(res)

    # ------------------------------------------------------------------
    def kpis(self):
        if not self.recent:
            return {"mean_e2e": 0.0, "ok_pct": 100.0, "early_pct": 0.0, "handovers": self.handovers,
                    "frames": 0, "forwarded_pct": 0.0, "dropped_pct": 0.0, "cloud_pct": 0.0}
        lat = [r[0] for r in self.recent]
        return {"mean_e2e": float(np.mean(lat)),
                "ok_pct": 100.0 * sum(r[1] for r in self.recent) / len(self.recent),
                "early_pct": 100.0 * sum(r[2] for r in self.recent) / len(self.recent),
                "handovers": self.handovers, "frames": self.frames,
                "forwarded_pct": 100.0 * self.forwarded / max(1, self.tasks),
                "dropped_pct": 100.0 * self.dropped / max(1, self.tasks),
                "cloud_pct": 100.0 * self.cloud_tasks / max(1, self.tasks)}

    def rsu_state(self):
        return [{"idx": r.idx, "name": r.name, "x": r.x, "queue": r.queue_len(self.now),
                 "busy": r.busy(self.now), "cores": len(r.core_free), "extra": r.extra, "cache": list(r.cache),
                 "speed": round(r.speed, 2), "served": r.served, "misses": r.misses, **self._resp_stats(r)}
                for r in self.rsus]

    @staticmethod
    def _resp_stats(node):
        d = node.resp
        return {"resp_avg": float(np.mean(d)) if d else None, "resp_last": d[-1] if d else None,
                "resp_max": max(d) if d else None}

    def cloud_state(self):
        c = self.cloud
        if c is None:
            return {"enabled": False}
        now = self.now
        return {"enabled": True, "cache": list(SERVICES), **self._resp_stats(c), "cores": len(c.core_free), "busy": c.busy(now), "queue": c.queue_len(now),
                "pool": c.pool, "pool_total": self.p.cloud_pool, "grants": c.grants, "pushes": c.pushes,
                "served": c.served, "wan_ms": self.p.wan_ms, "speed": self.p.cloud_speed,
                "events": [{"t": t, "kind": k, "rsu": i} for (t, k, i) in self.events if now - t < 1.5]}
