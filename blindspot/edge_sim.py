"""Mô phỏng offloading lên các cloudlet (server biên) bằng SimPy.

Mỗi khung hình từ xe tạo thành một DAG nhỏ:
    S1 (trên xe) --> [S2 YOLO  ||  S3 radar] --> hợp nhất (trên xe) --> cảnh báo
Mỗi task chạy trên một cloudlet cần có service tương ứng đã nằm trong cache.
Hạn chót mặc định: 3 giây (đề bài). Cloudlet bận thì chuyển sang cloudlet kế tiếp.

Ý tưởng offloading + service caching lấy cảm hứng từ repo
MR-Golzari/distributed-dag-offloading-caching (viết lại độc lập, không sao chép mã).
Chính sách `ect` (estimated completion time) là heuristic tham lam; đây là chỗ để cắm DQN.
"""
import random
import statistics
from collections import OrderedDict
from dataclasses import dataclass, field

import simpy


@dataclass
class SimParams:
    n_cloudlets: int = 5
    spacing_m: float = 300.0
    cores: int = 2
    cache_cap: int = 2                 # mỗi cloudlet cache được 2/3 service
    n_vehicles: int = 24
    offload_hz: float = 2.0            # số khung/giây mỗi xe gửi lên server
    duration_s: float = 120.0
    deadline_s: float = 3.0
    yolo_ms: float = 120.0             # lấy từ outputs/timings.json nếu có (nhân hệ số cloudlet)
    radar_ms: float = 25.0
    s1_local_ms: float = 4.0
    fusion_local_ms: float = 2.0
    frame_kb: float = 120.0
    radar_kb: float = 4.0
    uplink_mbps: float = 20.0
    hop_ms: float = 6.0                # độ trễ mỗi chặng backhaul giữa các cloudlet
    access_ms: float = 8.0             # độ trễ truy cập vô tuyến cơ bản
    busy_queue: int = 3                # hàng đợi >= ngưỡng này thì coi là "bận"
    hotspot: float = 0.7               # tỉ lệ xe tập trung quanh một vùng (kẹt xe)
    load_ms: dict = field(default_factory=lambda: {"yolo": 1500.0, "radar": 200.0})


class Cloudlet:
    def __init__(self, env, idx, x, p: SimParams, speed, cache):
        self.env, self.idx, self.x, self.p, self.speed = env, idx, x, p, speed
        self.res = simpy.Resource(env, capacity=p.cores)
        self.cache = OrderedDict((s, True) for s in cache)   # LRU
        self.loading = set()

    @property
    def backlog(self):
        return len(self.res.queue) + self.res.count

    def exec_s(self, service):
        base = self.p.yolo_ms if service == "yolo" else self.p.radar_ms
        return base / 1000.0 / self.speed

    def has(self, service):
        return service in self.cache

    def est_completion(self, service, hops):
        """Ước lượng thời gian hoàn thành: hop + (nạp model nếu thiếu cache) + chờ + chạy."""
        e = self.exec_s(service)
        miss = 0.0 if self.has(service) else self.p.load_ms[service] / 1000.0
        wait = (self.backlog / self.p.cores) * e
        return hops * self.p.hop_ms / 1000.0 + miss + wait + e

    def run(self, service):
        with self.res.request() as req:
            yield req
            if not self.has(service):
                yield self.env.timeout(self.p.load_ms[service] / 1000.0)   # cache miss
                self.cache[service] = True
                while len(self.cache) > self.p.cache_cap:
                    self.cache.popitem(last=False)
            self.cache.move_to_end(service)
            yield self.env.timeout(self.exec_s(service))


# ----------------------------- Chính sách chọn cloudlet -----------------------------
def policy_nearest(cands, service, p):
    """Luôn gửi server gần nhất, bận thì chờ."""
    return cands[0][0]


def policy_nearest_busy(cands, service, p):
    """Đúng quy trình của đề bài: server gần nhất; nếu bận -> server kế tiếp ..."""
    for c, _ in cands:
        if len(c.res.queue) < p.busy_queue:
            return c
    return min((c for c, _ in cands), key=lambda c: c.backlog)


def policy_ect(cands, service, p):
    """Chọn cloudlet có thời gian hoàn thành ước lượng nhỏ nhất (có xét cache + hàng đợi)."""
    return min(cands, key=lambda ch: ch[0].est_completion(service, ch[1]))[0]


POLICIES = {"nearest": policy_nearest, "nearest_busy": policy_nearest_busy, "ect": policy_ect}


# ----------------------------------- Mô phỏng -----------------------------------
def run_sim(policy_name, p: SimParams, seed=1):
    env = simpy.Environment()
    rng = random.Random(seed)
    policy = POLICIES[policy_name]

    services = ["yolo", "radar"]
    cloudlets = []
    for i in range(p.n_cloudlets):
        cache = rng.sample(services, k=min(p.cache_cap, len(services)))
        cloudlets.append(Cloudlet(env, i, i * p.spacing_m, p, speed=rng.uniform(0.8, 1.4), cache=cache))
    road = p.n_cloudlets * p.spacing_m
    hot_x = road * 0.4

    stats = {"issued": 0, "lat": [], "ok": 0, "n": 0, "tasks": 0, "forwarded": 0, "miss_events": 0}

    def task(veh_x, service, size_kb, rnd):
        cands = []
        near = min(range(p.n_cloudlets), key=lambda i: abs(cloudlets[i].x - veh_x))
        for c in sorted(cloudlets, key=lambda c: abs(c.x - veh_x)):
            cands.append((c, abs(c.idx - near)))
        target = policy(cands, service, p)
        hops = abs(target.idx - near)
        stats["tasks"] += 1
        if target.idx != near:
            stats["forwarded"] += 1
        if not target.has(service):
            stats["miss_events"] += 1
        up = p.access_ms / 1000 + size_kb * 8 / 1000 / p.uplink_mbps + hops * p.hop_ms / 1000
        yield env.timeout(up)
        yield env.process(target.run(service))
        yield env.timeout(p.access_ms / 1000 + hops * p.hop_ms / 1000)   # trả kết quả (nhỏ)

    def request(veh_x, k, vid):
        rnd = random.Random(hash((seed, vid, k)))
        t0 = env.now
        stats["issued"] += 1
        yield env.timeout(p.s1_local_ms / 1000)                       # S1 trên xe
        t2 = env.process(task(veh_x, "yolo", p.frame_kb, rnd))        # S2
        t3 = env.process(task(veh_x, "radar", p.radar_kb, rnd))       # S3
        yield t2 & t3
        yield env.timeout(p.fusion_local_ms / 1000)                   # hợp nhất + cảnh báo
        lat = env.now - t0
        stats["lat"].append(lat); stats["n"] += 1
        stats["ok"] += lat <= p.deadline_s

    def vehicle(vid):
        hot = rng.random() < p.hotspot
        x = rng.gauss(hot_x, 80) if hot else rng.uniform(0, road)
        speed = rng.uniform(1, 6) if hot else rng.uniform(8, 18)
        phase = rng.uniform(0, 1 / p.offload_hz)
        yield env.timeout(phase)
        k = 0
        while env.now < p.duration_s:
            xx = (x + speed * env.now) % road
            env.process(request(xx, k, vid))
            k += 1
            yield env.timeout(1 / p.offload_hz)

    for v in range(p.n_vehicles):
        env.process(vehicle(v))
    env.run(until=p.duration_s + 30)   # yêu cầu chưa xong sau mốc này tính là trượt hạn

    lat = sorted(stats["lat"])
    pct = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))]
    return {
        "policy": policy_name, "requests": stats["n"],
        "mean_s": statistics.mean(lat), "p95_s": pct(0.95), "p99_s": pct(0.99), "max_s": lat[-1],
        "deadline_ok_pct": 100.0 * stats["ok"] / stats["issued"],
        "forwarded_pct": 100.0 * stats["forwarded"] / stats["tasks"],
        "cache_miss_pct": 100.0 * stats["miss_events"] / stats["tasks"],
        "lat": lat,
    }
