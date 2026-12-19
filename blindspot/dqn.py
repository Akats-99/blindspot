"""Double Dueling DQN chọn RSU cho từng task (S2, S3).

- Dueling: tách luồng giá trị V(s) và lợi thế A(s,a).
- Double: chọn hành động bằng mạng online, đánh giá bằng mạng target (giảm ước lượng quá cao).
- Hành động = chọn 1 trong K RSU gần nhất (đã che những ứng viên không tồn tại).
Triển khai độc lập, lấy cảm hứng từ ý tưởng agent DQN cục bộ của repo MR-Golzari/distributed-dag-offloading-caching.
"""
import random
from collections import deque
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

from .rsu_env import K_CAND, STATE_DIM, Policy

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"
DEFAULT_WEIGHTS = MODEL_DIR / "dqn_offload.pt"


class DuelingQNet(nn.Module):
    def __init__(self, in_dim=STATE_DIM, n_act=K_CAND, hid=128):
        super().__init__()
        self.trunk = nn.Sequential(nn.Linear(in_dim, hid), nn.ReLU(), nn.Linear(hid, hid), nn.ReLU())
        self.value = nn.Sequential(nn.Linear(hid, 64), nn.ReLU(), nn.Linear(64, 1))
        self.adv = nn.Sequential(nn.Linear(hid, 64), nn.ReLU(), nn.Linear(64, n_act))

    def forward(self, x):
        h = self.trunk(x)
        a = self.adv(h)
        return self.value(h) + a - a.mean(dim=1, keepdim=True)


class DQNAgent:
    def __init__(self, gamma=0.9, lr=1e-3, buffer=60000, batch=128, target_sync=400, seed=0):
        torch.manual_seed(seed)
        self.rng = random.Random(seed)
        self.q = DuelingQNet()
        self.target = DuelingQNet()
        self.target.load_state_dict(self.q.state_dict())
        self.opt = torch.optim.Adam(self.q.parameters(), lr=lr)
        self.buf = deque(maxlen=buffer)
        self.gamma, self.batch, self.target_sync = gamma, batch, target_sync
        self.steps = 0
        self.loss_ema = None

    def act(self, state, mask, eps=0.0):
        valid = np.flatnonzero(mask)
        if eps > 0 and self.rng.random() < eps:
            return int(self.rng.choice(list(valid)))
        with torch.no_grad():
            q = self.q(torch.from_numpy(state).unsqueeze(0))[0].numpy()
        q = np.where(mask > 0, q, -1e9)
        return int(np.argmax(q))

    def push(self, s, a, r, s2, m2):
        self.buf.append((s, a, r, s2, m2))

    def learn(self):
        if len(self.buf) < self.batch * 4:
            return
        batch = self.rng.sample(self.buf, self.batch)
        s = torch.from_numpy(np.stack([b[0] for b in batch]))
        a = torch.tensor([b[1] for b in batch]).unsqueeze(1)
        r = torch.tensor([b[2] for b in batch], dtype=torch.float32)
        s2 = torch.from_numpy(np.stack([b[3] for b in batch]))
        m2 = torch.from_numpy(np.stack([b[4] for b in batch]))
        with torch.no_grad():
            q_online = self.q(s2).masked_fill(m2 == 0, -1e9)
            a_star = q_online.argmax(dim=1, keepdim=True)          # Double: chọn bằng online
            q_next = self.target(s2).gather(1, a_star).squeeze(1)  # ...đánh giá bằng target
            y = r + self.gamma * q_next
        q_sa = self.q(s).gather(1, a).squeeze(1)
        loss = nn.functional.smooth_l1_loss(q_sa, y)
        self.opt.zero_grad()
        loss.backward()
        nn.utils.clip_grad_norm_(self.q.parameters(), 5.0)
        self.opt.step()
        self.steps += 1
        self.loss_ema = loss.item() if self.loss_ema is None else 0.98 * self.loss_ema + 0.02 * loss.item()
        if self.steps % self.target_sync == 0:
            self.target.load_state_dict(self.q.state_dict())

    def save(self, path=DEFAULT_WEIGHTS):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        torch.save(self.q.state_dict(), path)


class DQNPolicy(Policy):
    """Chính sách chạy suy luận (tham lam) bằng trọng số đã huấn luyện."""
    name = "dqn"

    def __init__(self, weights=DEFAULT_WEIGHTS):
        self.net = DuelingQNet()
        self.net.load_state_dict(torch.load(weights, map_location="cpu"))
        self.net.eval()

    @staticmethod
    def available(weights=DEFAULT_WEIGHTS):
        return Path(weights).exists()

    def select(self, env, veh, task, cands, t):
        s, mask = env.features(veh, task, cands, t)
        with torch.no_grad():
            q = self.net(torch.from_numpy(s).unsqueeze(0))[0].numpy()
        return int(np.argmax(np.where(mask > 0, q, -1e9)))


class TrainingPolicy(Policy):
    """Chính sách ε-tham lam, lưu chuyển tiếp và học ngay trong lúc mô phỏng."""
    name = "dqn_train"

    def __init__(self, agent: DQNAgent, eps=1.0, learn_every=4):
        self.agent, self.eps, self.learn_every = agent, eps, learn_every
        self.pending = None
        self.n = 0

    def select(self, env, veh, task, cands, t):
        s, mask = env.features(veh, task, cands, t)
        if self.pending is not None:
            ps, pa, pr = self.pending
            self.agent.push(ps, pa, pr, s, mask)
        a = self.agent.act(s, mask, self.eps)
        self.pending = (s, a, None)
        return a

    def feedback(self, env, reward):
        if self.pending is not None:
            s, a, _ = self.pending
            self.pending = (s, a, reward)
        self.n += 1
        if self.n % self.learn_every == 0:
            self.agent.learn()
