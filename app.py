"""Giao diện web (Streamlit) cho hệ thống cảnh báo va chạm điểm mù.

Chạy:  streamlit run app.py
"""
import tempfile
from pathlib import Path

import cv2
import pandas as pd
import streamlit as st

from blindspot import config
from blindspot.edge_sim import POLICIES, SimParams, run_sim
from blindspot.pipeline import BlindSpotPipeline

st.set_page_config(page_title="Cảnh báo điểm mù", page_icon="🚗", layout="wide")
st.title("🚗 Cảnh báo va chạm điểm mù")

tab_live, tab_sim = st.tabs(["Giám sát video", "Mô phỏng server biên"])

STATUS = {
    "AN TOAN": ("success", "✅ AN TOÀN"),
    "CANH BAO": ("warning", "⚠️ CẢNH BÁO: có xe tiến lại điểm mù"),
    "NGUY HIEM": ("error", "🚨 NGUY HIỂM: xe trong điểm mù!"),
}

# ------------------------------------------------------------------ Tab 1
with tab_live:
    left, right = st.columns([3, 1])
    with st.sidebar:
        st.header("Cấu hình")
        src_kind = st.radio("Nguồn video", ["Video demo", "Tải video lên", "Webcam"])
        uploaded = st.file_uploader("Chọn video", type=["mp4", "avi", "mov", "mkv"]) \
            if src_kind == "Tải video lên" else None
        model_path = st.text_input("Đường dẫn model (.pt)", config.MODEL_PATH)
        conf = st.slider("Ngưỡng tin cậy YOLO", 0.1, 0.9, config.CONF, 0.05)
        use_gate = st.checkbox("Dùng Service 1 để bỏ qua khung không có chuyển động", True)
        skip = st.slider("Xử lý mỗi N khung (tăng để chạy nhanh hơn)", 1, 5, 1)

    start = left.button("▶ Bắt đầu", type="primary")
    st.caption("Muốn dừng: bấm lại nút Bắt đầu hoặc đổi cấu hình bên trái.")
    banner = left.empty()
    frame_box = left.empty()
    with right:
        st.subheader("Thời gian xử lý")
        m_total = st.empty(); m_yolo = st.empty(); m_motion = st.empty()
        st.subheader("Nhật ký cảnh báo")
        log_box = st.empty()

    if start:
        if src_kind == "Video demo":
            path = Path("outputs/demo.mp4")
            if not path.exists():
                st.error("Chưa có outputs/demo.mp4. Hãy chạy `python make_demo_video.py` trước.")
                st.stop()
            source = str(path)
        elif src_kind == "Tải video lên":
            if uploaded is None:
                st.error("Hãy chọn một video để tải lên.")
                st.stop()
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=Path(uploaded.name).suffix)
            tmp.write(uploaded.read()); tmp.close()
            source = tmp.name
        else:
            source = 0

        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            st.error("Không mở được nguồn video.")
            st.stop()
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        try:
            pipe = BlindSpotPipeline(w, h, model_path, use_gate=use_gate, conf=conf)
        except Exception as e:      # model sai đường dẫn, v.v.
            st.error(f"Không tải được model: {e}")
            st.stop()

        events, idx = [], 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            idx += 1
            if idx % skip:
                continue
            res = pipe.process(frame, idx / fps)
            kind, text = STATUS[res["level"]]
            getattr(banner, kind)(text)
            frame_box.image(cv2.cvtColor(pipe.draw(frame, res), cv2.COLOR_BGR2RGB),
                            width="stretch")
            tm = res["timings"]
            m_total.metric("Tổng / khung", f"{tm['total_ms']:.0f} ms",
                           help=f"Hạn chót toàn hệ thống: {config.DEADLINE_S:.0f} s")
            m_yolo.metric("YOLO (Service 2)", f"{tm['s2_yolo_ms']:.0f} ms" if "s2_yolo_ms" in tm else "bỏ qua")
            m_motion.metric("Chuyển động (Service 1)", f"{tm['s1_motion_ms']:.1f} ms")
            if res["event"]:
                events.insert(0, res["event"])
                log_box.dataframe(pd.DataFrame(events), hide_index=True, width="stretch")
        cap.release()
        banner.info(f"Đã xử lý xong. Số lần phát cảnh báo nguy hiểm: {len(events)}")

# ------------------------------------------------------------------ Tab 2
with tab_sim:
    st.write("So sánh các chính sách chọn server khi nhiều xe cùng gửi dữ liệu lên "
             f"(hạn chót {config.DEADLINE_S:.0f} s). Đây là mô phỏng với tham số giả định.")
    c1, c2, c3, c4 = st.columns(4)
    n_veh = c1.slider("Số xe", 5, 80, 24)
    n_cl = c2.slider("Số cloudlet", 2, 10, 5)
    cores = c3.slider("Lõi mỗi cloudlet", 1, 8, 2)
    cache_cap = c4.selectbox("Cache mỗi cloudlet (số service)", [2, 1], index=0)
    c5, c6, c7 = st.columns(3)
    yolo_ms = c5.slider("Thời gian YOLO trên server (ms)", 20, 500, 60)
    deadline = c6.slider("Hạn chót (s)", 1.0, 5.0, config.DEADLINE_S, 0.5)
    seeds = c7.slider("Số lần chạy lấy trung bình", 1, 5, 2)

    if st.button("▶ Chạy mô phỏng"):
        p = SimParams(n_vehicles=n_veh, n_cloudlets=n_cl, cores=cores, cache_cap=cache_cap,
                      yolo_ms=float(yolo_ms), deadline_s=float(deadline), duration_s=60.0)
        rows, cdf = [], {}
        bar = st.progress(0.0)
        for i, name in enumerate(POLICIES):
            runs = [run_sim(name, p, seed=s) for s in range(1, seeds + 1)]
            avg = lambda k: sum(r[k] for r in runs) / len(runs)
            rows.append({"Chính sách": name, "Trung bình (s)": round(avg("mean_s"), 3),
                         "p95 (s)": round(avg("p95_s"), 3),
                         "Đạt hạn chót (%)": round(avg("deadline_ok_pct"), 1),
                         "Chuyển server (%)": round(avg("forwarded_pct"), 1),
                         "Miss cache (%)": round(avg("cache_miss_pct"), 1)})
            lat = runs[0]["lat"]
            cdf[name] = pd.Series([100 * (k + 1) / len(lat) for k in range(len(lat))],
                                  index=lat)
            bar.progress((i + 1) / len(POLICIES))
        df = pd.DataFrame(rows)
        st.dataframe(df, hide_index=True, width="stretch")
        st.bar_chart(df.set_index("Chính sách")["Đạt hạn chót (%)"])
        st.caption("Độ trễ trung bình và p95 chỉ tính trên các yêu cầu đã hoàn thành; "
                   "'Đạt hạn chót' tính trên mọi yêu cầu đã gửi.")
