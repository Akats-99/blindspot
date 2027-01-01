"""Ghi kết quả mỗi lần chạy vào results/<tên bài toán>_<ngày-tháng-năm>/ (values.csv, latency_shares.csv + biểu đồ).

Mỗi lần Reset là một lần chạy mới. Trong một ngày chạy nhiều lần thì thư mục sau có thêm _2, _3...
(tên thư mục không được chứa dấu "/" nên ngày viết dạng 01-01-2027).
Mỗi file log tối đa MAX_LINES dòng (kể cả dòng tiêu đề); đầy thì bỏ dòng cũ nhất.
Mỗi dòng gộp 1 giây mô phỏng.
"""
import atexit
import csv
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "results"
MAX_LINES = 1000
SHARES = ("mang", "cho", "nap_model", "xu_ly")
VALUE_COLS = ("thoi_gian_mp_s", "so_khung", "e2e_tb_s", "e2e_max_s", "dat_han_pct", "thoat_som_pct",
              "len_cloud_pct", "bi_bo_khung", "hang_doi_rsu", "so_o_to", "o_to_dung_yen")
SHARE_COLS = ("thoi_gian_mp_s", "so_khung_gui_di") + tuple(f"{s}_pct" for s in SHARES) + tuple(f"{s}_ms" for s in SHARES)


def breakdown(res, fusion_default_ms=2.0):
    """Tách độ trễ E2E (ms) của một khung thành: mạng, chờ, nạp model, xử lý. Lấy theo nhánh S2/S3 xong sau."""
    branch = max(res["s2"], res["s3"], key=lambda r: r["finish"])
    s4 = res["s4"]
    total = res["e2e"] * 1000.0
    if branch.get("dropped"):                               # bị bỏ vì quá tải: tính toàn bộ là chờ
        return {"mang": 0.0, "cho": total, "nap_model": 0.0, "xu_ly": 0.0}
    wait = branch["wait_ms"] + s4["wait_ms"]
    load = branch["load_ms"] + s4["load_ms"]
    run = res["s1_ms"] + branch["exec_ms"] + s4["exec_ms"] + res.get("fusion_ms", fusion_default_ms)
    return {"mang": max(0.0, total - wait - load - run), "cho": wait, "nap_model": load, "xu_ly": run}


class RunLogger:
    def __init__(self, env, problem="Canh_bao_diem_mu", info="", root=ROOT):
        self.env, self.root, self.info = env, Path(root), info
        self.problem = re.sub(r'[<>:"/\\|?*\s]+', "_", str(problem)).strip("_.") or "Canh_bao_diem_mu"
        self.dir = None                       # chỉ tạo thư mục khi thật sự có dữ liệu
        self.values = deque(maxlen=MAX_LINES - 1)
        self.shares = deque(maxlen=MAX_LINES - 1)
        self.lock = threading.RLock()
        self.sec, self.frames = None, []
        self.dirty, self.closed, self.last_plot = False, False, 0.0
        threading.Thread(target=self._loop, daemon=True).start()
        atexit.register(self.close)

    # ---- nhận dữ liệu -------------------------------------------------------
    def add(self, res):
        with self.lock:
            if self.closed:
                return
            sec = int(res["t"])
            if self.sec is not None and sec != self.sec:
                self._commit()
            self.sec = sec
            self.frames.append(res)

    def _commit(self):
        f, env = self.frames, self.env
        if not f:
            return
        n = len(f)
        lat = [r["e2e"] for r in f]
        sent = [r for r in f if not r["early"]]
        dropped = sum(bool(r["s2"].get("dropped") or r["s3"].get("dropped")) for r in sent)
        self.values.append((
            self.sec, n, round(sum(lat) / n, 4), round(max(lat), 4),
            round(100 * sum(v <= env.p.deadline for v in lat) / n, 2), round(100 * (n - len(sent)) / n, 2),
            round(100 * sum(bool(r.get("cloud")) for r in sent) / max(1, len(sent)), 2), dropped,
            sum(r.queue_len(env.now) for r in env.rsus), len(env.vehicles),
            sum(v.stopped for v in env.vehicles)))
        if sent:
            parts = [breakdown(r) for r in sent]
            ms = [sum(p[s] for p in parts) / len(parts) for s in SHARES]
            tot = sum(ms) or 1.0
            self.shares.append((self.sec, len(sent), *(round(100 * v / tot, 2) for v in ms), *(round(v, 2) for v in ms)))
        self.frames = []
        self.dirty = True

    # ---- ghi file -----------------------------------------------------------
    def _make_dir(self):
        base = f"{self.problem}_{datetime.now():%d-%m-%Y}"
        k = 1
        while True:
            d = self.root / (base if k == 1 else f"{base}_{k}")
            try:
                d.mkdir(parents=True, exist_ok=False)
                break
            except FileExistsError:
                k += 1
        self.dir = d
        (d / "thong_tin.txt").write_text(f"Bat dau: {datetime.now():%d/%m/%Y %H:%M:%S}\n{self.info}\n", encoding="utf-8")
        print(f"[results] Ket qua lan chay nay: {d}")

    def flush(self, plot=False):
        with self.lock:
            if not self.values or not (self.dirty or plot):
                return
            try:
                if self.dir is None:
                    self._make_dir()
                for name, cols, rows in (("values.csv", VALUE_COLS, self.values),
                                         ("latency_shares.csv", SHARE_COLS, self.shares)):
                    with open(self.dir / name, "w", newline="", encoding="utf-8-sig") as fh:
                        w = csv.writer(fh)
                        w.writerow(cols)
                        w.writerows(rows)
                if plot or time.time() - self.last_plot > 10:
                    self._plot()
                    self.last_plot = time.time()
                self.dirty = False
            except OSError as e:                      # ví dụ file đang mở trong Excel: thử lại lần sau
                print(f"[results] Chua ghi duoc ({e}); se thu lai.")

    def _plot(self):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        def save(fig, name):
            FigureCanvasAgg(fig)
            fig.tight_layout()
            fig.savefig(self.dir / name, dpi=110)

        cols = list(zip(*self.values))
        t = cols[0]
        fig = Figure(figsize=(10, 9))
        ax = fig.subplots(3, 1, sharex=True)
        ax[0].plot(t, cols[2], label="trung bình")
        ax[0].plot(t, cols[3], label="chậm nhất", alpha=0.5)
        ax[0].set_ylabel("Độ trễ E2E (s)")
        ax[0].legend()
        ax[1].plot(t, cols[4], label="đạt hạn")
        ax[1].plot(t, cols[5], label="thoát sớm")
        ax[1].plot(t, cols[6], label="lên Cloud")
        ax[1].set_ylabel("%")
        ax[1].set_ylim(-3, 103)
        ax[1].legend()
        ax[2].plot(t, cols[8], color="tab:orange")
        ax[2].set_ylabel("Tổng hàng đợi RSU")
        ax[2].set_xlabel("thời gian mô phỏng (s)")
        save(fig, "values.png")

        if not self.shares:
            return
        cols = list(zip(*self.shares))
        labels = ("mạng", "chờ", "nạp model", "xử lý")
        fig = Figure(figsize=(11, 4.5))
        a, b = fig.subplots(1, 2, gridspec_kw={"width_ratios": [2.2, 1]})
        a.stackplot(cols[0], *cols[2:6], labels=labels)
        a.set_ylim(0, 100)
        a.set_xlabel("thời gian mô phỏng (s)")
        a.set_ylabel("tỉ lệ độ trễ (%)")
        a.legend(loc="lower left")
        weight = sum(cols[1])
        avg = [sum(v * n for v, n in zip(c, cols[1])) / weight for c in cols[6:10]]
        a2 = b.bar(labels, avg, color=["C0", "C1", "C2", "C3"])
        b.bar_label(a2, fmt="%.0f")
        b.set_ylabel("trung bình (ms)")
        save(fig, "latency_shares.png")

    def _loop(self):
        while not self.closed:
            time.sleep(2)
            self.flush()

    def close(self):
        with self.lock:
            if self.closed:
                return
            self._commit()
            self.flush(plot=True)
            self.closed = True
