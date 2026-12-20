# Blind-Spot Cockpit — cảnh báo va chạm điểm mù (YOLO + radar + RSU + DQN), logic 100% Python

## Cách chạy

### 1. Chạy giao diện Cockpit (khuyên dùng)
**Lần đầu cài đặt** (trong thư mục gốc dự án):
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python server.py            # rồi mở http://127.0.0.1:8000
```

**Những lần chạy sau:**
```powershell
.venv\Scripts\Activate.ps1
python server.py
```
> **Lưu ý trên Windows PowerShell:** Nếu gặp lỗi không chạy được `Activate.ps1` (do Execution Policy), chạy một lần lệnh `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` hoặc chạy trực tiếp không cần kích hoạt venv: `.venv\Scripts\python.exe server.py`.

Python lo toàn bộ logic (YOLO, DQN, RSU, rủi ro lai); thư mục `web/` chỉ là giao diện HTML/JS để vẽ và gọi API.

**Cách dùng nhanh:** bấm *Chạy Auto* → quan sát buồng lái (4 camera, xi-nhan Trái/Phải làm đổi mức rủi ro điểm mù bên đó) →
tab *Bản đồ Edge–Cloud* (RSU, hàng đợi, cache, handover) → tab *Luồng DAG & Độ trễ* (thời gian từng nút S1→S2‖S3→S4).
Tab *Camera Thực Tế*: **Bật Camera** (webcam, nhận diện YOLO thật) hoặc **Tải ảnh**; chọn hướng bằng 4 nút dưới buồng lái.
Đối tượng thật sẽ xuất hiện trong buồng lái và đi qua DAG mô phỏng RSU với thời gian YOLO đo thật.

### 2. Chạy các công cụ khác (CLI & Streamlit)
```powershell
# Tạo video demo tổng hợp (nếu chưa có video thật)
python make_demo_video.py --out outputs/demo.mp4

# Chạy pipeline trên video hoặc webcam (0)
python main_video.py --source outputs/demo.mp4 --out outputs/result.mp4
python main_video.py --source 0 --show

# Chạy mô phỏng SimPy so sánh các chính sách offloading
python main_sim.py
python main_sim.py --vehicles 40 --yolo-ms 150 --timings outputs/timings.json

# Chạy giao diện Streamlit
streamlit run app.py
```

## Kiến trúc
| Thành phần | Việc | File |
|---|---|---|
| S1 early-exit | Không có vật/chuyển động trong phạm vi cảnh báo ⇒ không gửi lên RSU | `world.py`, `motion.py` |
| S2 | YOLOv8 + ByteTrack (có người đi bộ), khoảng cách theo mô hình lỗ kim | `detector.py`, `risk.py` |
| S3 | Radar đo rộng/cao — **mô phỏng** | `sensor.py` |
| S4 | Rủi ro lai = luật TTC + MLP | `risk_mlp.py` |
| Offloading | Môi trường RSU/handover/cache/hàng đợi, chính sách chọn RSU | `rsu_env.py` |
| Agent | Double Dueling DQN chọn RSU cho S2, S3 | `dqn.py`, `train_dqn.py` |
| Buồng lái | Xe + vật xung quanh, 4 camera, độ trễ cảnh báo = E2E mô phỏng | `world.py` |
| Server | FastAPI + `/api/detect` (ảnh → YOLO → rủi ro → RSU) | `server.py` |

Các công cụ cũ vẫn dùng được: `main_video.py` (video → video cảnh báo), `main_sim.py` (SimPy), `app.py` (Streamlit).

## Huấn luyện lại
```powershell
python train_dqn.py --episodes 80          # models/dqn_offload.pt + outputs/dqn_eval.json (vài phút, CPU)
python -m blindspot.risk_mlp               # models/risk_mlp.npz + .json
```

## Kết quả đo được và giới hạn (đọc trước khi đưa vào báo cáo)
- **Rủi ro lai (MLP):** huấn luyện/đánh giá trên dữ liệu **tổng hợp** do mô phỏng động học sinh ra, **không phải dữ liệu thực**.
  Trên tập giữ lại: MLP precision 0.76 / recall 0.85; chỉ luật TTC precision 0.26 / recall 0.45; lai recall 0.92 nhưng precision 0.49
  (lai bắt nhiều ca nguy hiểm hơn nhưng báo nhầm nhiều hơn). Xem `models/risk_mlp.json`.
- **DQN (γ=0.3, 150 episode):** trên 6 seed không dùng khi huấn luyện, cấu hình mặc định (2 lõi, cache đủ): đạt hạn 3 s ở 100% yêu cầu với 25, 45 và 60 xe
  (độ trễ TB 0.17 / 0.19 / 0.32 s), **ngang heuristic ECT** (0.17 / 0.19 / 0.27 s) và hơn hẳn "luôn gần nhất" (43–48%) và "ngẫu nhiên" (1–2% ở 45–60 xe).
  Bản γ=0.9 đầu tiên kém hơn (chỉ 84% đạt hạn khi quá tải), xem `outputs/dqn_eval_g09.json`. Lưu ý: đánh giá chỉ ở một cấu hình mạng/RSU giả định;
  ECT là heuristic biết sẵn thời gian chờ nên DQN không thể "vượt" nhiều, chỉ cho thấy học được chính sách tương đương mà không cần công thức.
- **RSU/mạng/handover:** mọi tham số (băng thông, độ trễ, 30 ms handover, tốc độ RSU, timeout 5 s) là **giả định**, chưa đo từ mạng thật.
- **Radar:** mô phỏng (kích thước lớp xe + nhiễu). Muốn dùng radar thật, thay `SimulatedRadar.measure`.
- **Khoảng cách/TTC từ camera:** ước lượng bằng chiều cao bbox và chiều cao thực điển hình; cần hiệu chỉnh `FOCAL_RATIO` theo camera thật.
  Webcam laptop không phải camera xe: số đo chỉ mang tính minh hoạ.
- **Camera thực tế → buồng lái:** đối tượng được đặt vào toạ độ xe theo khoảng cách + góc; mô hình chưa tính độ cao lắp camera, méo ống kính.
- Model COCO không có lớp "xe ba gác": cần tự gán nhãn và `train.py`.
- Ý tưởng offloading + caching + DQN tham khảo repo MR-Golzari/distributed-dag-offloading-caching (viết lại độc lập; repo chưa ghi license). Khi viết báo cáo hãy trích dẫn bài báo gốc.
