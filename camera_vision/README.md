# Camera Vision

Thư mục `camera_vision/` chứa mã nguồn thị giác máy tính đọc luồng RTSP 1080p từ camera IP EZVIZ, định vị 4 ô đỗ chữ P, 2 trụ sạc EV, nhận diện trạng thái xe, cổng sạc, súng sạc, điều khiển barie tự động 2 chiều và gửi dữ liệu sang ESP32 qua LAN UDP.

## 1. Cách khởi chạy

- Cách 1: chạy file `run_app.bat` trong thư mục `camera_vision/`.
- Cách 2: chạy bằng PowerShell:
  ```powershell
  python app.py
  ```
  Có thể thêm `--auto-connect` để tự kết nối camera khi mở ứng dụng.

## 2. Cấu trúc thư mục

```text
camera_vision/
|-- app.py                         # Giao dien CustomTkinter, luong xu ly chinh va ve OSD
|-- core/
|   |-- ai_detector.py             # Dinh vi 4 o do chu P va 2 tru sac EV
|   |-- car_detector.py            # Nhan dien xe trong o va phan loai trang thai do
|   |-- cable_detector.py          # Nhan dien cong sac, day sac va xac nhan cam sung sac
|   |-- barrier_detector.py        # Nhan dien xe 2 chieu quanh barie va kiem chung can barie
|   |-- state_stabilizer.py        # Bo loc on dinh trang thai theo thoi gian
|   |-- roi_pipeline_optimizer.py  # Cat vung ROI va bo loc khung hinh tinh
|   |-- esp_edge_link.py           # Giao tiep truc tiep UDP LAN :18892 voi ESP32
|   `-- web_bridge.py              # Dong goi trang thai va gui anh canh bao P2 sang Cloud Hub
|-- config/                        # Cau hinh camera, toa do 4 o, 2 tru EV va barie
|-- models/                        # Mo hinh ONNX/PyTorch (phan loai xe, day sac, cong sac)
|-- tools/                         # Script huan luyen mo hinh va do hieu nang
|-- tests/                         # Bo kiem thu tu dong
|-- Formula_Training/              # Tai lieu cong thuc toan hoc va danh gia
`-- requirements.txt               # Danh sach thu vien Python
```

## 3. Chức năng chính

### 3.1. Quét và khóa vị trí 4 ô đỗ
- Tự động quét 4 ô chữ P và 2 trụ sạc EV từ khung hình camera, chờ ổn định rồi khóa tọa độ vào `config/slots_config.json` và `config/ev_chargers_config.json`.
- Hỗ trợ mở khóa để căn chỉnh lại khi camera hoặc sa bàn thay đổi vị trí.

### 3.2. Phân loại trạng thái đỗ xe và sạc
1. **Trống (`[Trong]`):** viền nét đứt màu trắng.
2. **Đỗ đúng vị trí (`[DO DUNG - CHUA CO DAY]`):** viền nét đứt màu xanh lá.
3. **Đỗ chéo (`[DO CHEO - CAN CHINH THANG]`):** viền nét đứt màu vàng cam khi góc lệch thân xe vượt ngưỡng cho phép.
4. **Đỗ lệch vạch (`[DO LECH VACH!]`):** viền nét đứt màu đỏ khi thân xe đè vạch hoặc nhô quá giới hạn phía trước.
5. **Dây trong ô chưa cắm (`[DAY TRONG O - CHUA KET NOI]`):** viền nét đứt màu xanh lam sáng.
6. **Đã cắm dây (`[DA CAM DAY]`):** viền nét liền màu xanh ngọc khi súng sạc cắm khớp vào cổng sạc của xe đỗ đúng ô.

### 3.3. Kiểm thử tự động

```powershell
python tests/test_suite_parking_detection.py
python tests/test_barrier_auto_control.py
python tests/test_edge_direct_handshake.py
```
