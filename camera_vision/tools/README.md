# Công cụ huấn luyện và tiện ích (`camera_vision/tools/`)

Thư mục này chứa các script huấn luyện mô hình AI, tạo dữ liệu mẫu, đo hiệu năng và dọn cấu hình cho `camera_vision`.

## Danh sách công cụ chính

- `train_car_model.py` / `train_car_model_gpu.py`: huấn luyện mô hình phân loại xe trong ô đỗ (CPU / GPU) và xuất sang ONNX.
- `train_port_detector.py`: huấn luyện mô hình `EVPortNet` định vị cổng sạc trên thân xe và xuất `models/ev_port_detector.onnx`.
- `train_cable_model.py`: huấn luyện mô hình phân loại trạng thái cắm dây sạc `EVCableCNN`.
- `generate_synthetic_cars.py`: sinh dữ liệu ảnh mô phỏng phục vụ huấn luyện.
- `benchmark_roi_latency.py`: đo tốc độ và độ trễ của pipeline ROI.
- `export_barrier_and_changelog_report.py`: xuất biểu đồ và báo cáo đánh giá barie 2 chiều.
- `restart_clean.py`: dọn cache và khởi động lại ứng dụng sạch.
- `clean_ezviz_config.bat`: dọn cấu hình Ezviz Studio cục bộ trên Windows.
