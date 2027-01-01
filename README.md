# Blind-Spot Cockpit — cảnh báo va chạm điểm mù (YOLO + radar + RSU + DQN), logic 100% Python

## Chạy giao diện Cockpit (khuyên dùng)
```powershell
pip install -r requirements.txt
python server.py            # rồi mở http://127.0.0.1:8000
```
Python lo toàn bộ logic (YOLO, DQN, RSU, rủi ro lai); thư mục `web/` chỉ là giao diện HTML/JS để vẽ và gọi API.

**Cách dùng nhanh:** bấm *Chạy Auto* → quan sát buồng lái (4 camera, xi-nhan Trái/Phải làm đổi mức rủi ro điểm mù bên đó) →
tab *Bản đồ Edge–Cloud* (RSU, hàng đợi, cache, handover) → tab *Luồng DAG & Độ trễ* (thời gian từng nút S1→S2‖S3→S4).
Tab *Camera Thực Tế*: **Bật Camera** (webcam, nhận diện YOLO thật) hoặc **Tải ảnh**; chọn hướng bằng 4 nút dưới buồng lái.
Đối tượng thật sẽ xuất hiện trong buồng lái và đi qua DAG mô phỏng RSU với thời gian YOLO đo thật.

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

## Cánh trái/phải theo hình mẫu và tình huống dừng lề (mới)
- `blindspot/zones.py`: đa giác 2 cánh theo hình TRƯỚC / SAU (cánh trái dài hơn cánh phải). Hình vẽ không theo tỉ lệ nên chiều rộng
  cánh đặt `WING_W = 3.6 m` (khoảng 1 làn) - sửa số trong `zones.py` nếu muốn khác.
- Ô "Cánh" trên giao diện có 3 chế độ: **Ghép TRƯỚC+SAU** (mặc định; hình TRƯỚC là vùng xét, hình SAU vẽ đậm hơn),
  **Theo số xe** (D = TRƯỚC, R = SAU, P/N = ghép) và **Theo camera** (camera trước = TRƯỚC, camera sau = SAU).
- Nút số P/R/N/D bấm được: D chạy tới, R lùi (tối đa 10 km/h), P/N đứng yên.
- Ô "Tình huống": bình thường / xe mình dừng lề TRÁI / PHẢI (số P, vẫn đủ 4 hướng cảnh báo) /
  xe khác đỗ lề TRÁI / PHẢI (một số xe đỗ bất ngờ nhập làn). Các tham số này là giả định mô phỏng, không phải số đo thực.

## Tầng Cloud (mới)
`blindspot/rsu_env.py` có thêm lớp `Cloud` (bật/tắt bằng ô "Cloud" trên giao diện hoặc `EnvParams(cloud_enabled=...)`), ba vai trò:
1. **Nhận việc tràn**: Cloud là hành động thứ 6 của DQN (cạnh 5 RSU gần nhất). Nhiều lõi và nhanh hơn (x3) nhưng xa (WAN 60 ms một chiều,
   băng thông 50 Mbps) và bị phạt nhỏ 0.05 trong reward để DQN không lạm dụng.
2. **Phân phát tài nguyên**: mỗi 1 s Cloud cấp thêm lõi (kho 6 lõi, mỗi RSU tối đa +2) cho RSU có hàng đợi >= 3, thu hồi khi rảnh.
3. **Kho model**: RSU thiếu model phải tải từ Cloud (thêm 2 lượt WAN); Cloud chủ động đẩy model được yêu cầu nhiều xuống cache RSU.
Trên bản đồ: biểu tượng Cloud phía trên, đường tím = việc đẩy lên Cloud, "+n" cạnh RSU = lõi được cấp thêm, ô KPI "Lên Cloud" và "cấp lõi / đẩy model".
Toàn bộ số WAN/lõi/tốc độ là GIẢ ĐỊNH (sửa trong `EnvParams`). DQN đã huấn luyện lại (không gian hành động đổi từ 5 lên 6), kết quả: `outputs/dqn_eval_cloud.json`.
Đo trên 6 seed chưa thấy khi huấn luyện, 40 s mô phỏng: có Cloud, 60 xe, 1 lõi/RSU: DQN đạt hạn 100% (mean 0.191 s), ECT 100% (0.195 s);
khi TẮT Cloud cùng điều kiện: ECT 49%, DQN 34% (DQN huấn luyện chủ yếu có Cloud nên yếu khi tắt Cloud).

## Thư mục inputs/ (tham số đầu vào)
`inputs/params.yaml` gom các tham số hay chỉnh: RSU (số lõi, cache, băng thông...), Cloud (số lõi, tốc độ, WAN, cấp lõi...),
thời gian xử lý từng service, và hình dạng hai cánh điểm mù. **Sửa file rồi bấm Reset trên giao diện** là có hiệu lực, không cần khởi động lại server.
Tham số sai tên hoặc sai kiểu sẽ bị bỏ qua và hiện cảnh báo ở thanh thông báo; file hỏng thì dùng mặc định. Mục `mo_phong` là giá trị mặc định của các ô Xe, km/h, RSU, Cloud khi mở trang.
Lưu ý: DQN đã huấn luyện với tham số mặc định; đổi mạnh tham số (ví dụ WAN rất lớn) thì nên chạy lại `train_dqn.py`.

## Cài đặt giao thông trên tab Bản đồ (mới)
Chỉnh % ô tô đứng yên, số xe máy, xe đạp, người đi bộ ngay trên tab **Bản đồ Edge–Cloud** (hoặc mặc định trong mục `mo_phong` của `inputs/params.yaml`).
Ô tô đứng yên vẫn kết nối máy trạm; xe máy, xe đạp, người đi bộ không kết nối (chỉ mô phỏng và hiển thị, không tạo tải).
Bảng RSU có thêm thời gian trả về (giây): trung bình, lần cuối, chậm nhất (100 khung gần nhất của mỗi nút, gồm cả Cloud).

## Thư mục results/ (kết quả mỗi lần chạy trên giao diện)
Mỗi lần chạy (tính từ lúc mở server hoặc bấm Reset) tạo một thư mục `results/<ten_bai_toan>_<ngày-tháng-năm>` (chạy nhiều lần trong ngày thì thêm `_2`, `_3`...).
- `values.csv`: mỗi dòng là 1 giây mô phỏng (độ trễ, % đạt hạn, % thoát sớm, % lên Cloud, hàng đợi...).
- `latency_shares.csv`: tỉ lệ (%) và ms của 4 phần độ trễ: mạng, chờ, nạp model, xử lý (khung gửi lên RSU/Cloud).
- `values.png`, `latency_shares.png`: biểu đồ. `thong_tin.txt`: cấu hình lúc bắt đầu chạy.

Mỗi CSV tối đa 1000 dòng (đầy thì bỏ dòng cũ nhất). Tên bài toán đổi ở `ten_bai_toan` trong `inputs/params.yaml`.
Cài đặt đổi giữa chừng (tỉ lệ xe đứng yên...) không ghi lại trong `thong_tin.txt`.

## Huấn luyện lại
```powershell
python train_dqn.py --episodes 80          # models/dqn_offload.pt + outputs/dqn_eval.json (vài phút, CPU)
python -m blindspot.risk_mlp               # models/risk_mlp.npz + .json
```

## Kết quả đo được và giới hạn (đọc trước khi đưa vào báo cáo)
- **Rủi ro lai (MLP):** huấn luyện/đánh giá trên dữ liệu **tổng hợp** do mô phỏng động học sinh ra, **không phải dữ liệu thực**.
  Trên tập giữ lại: MLP precision 0.78 / recall 0.82; chỉ luật TTC precision 0.28 / recall 0.56; lai recall 0.89 nhưng precision 0.47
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
