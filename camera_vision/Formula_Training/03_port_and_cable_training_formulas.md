# 5. Nhận diện cổng sạc và dây sạc

Mã nguồn: core/cable_detector.py, tools/train_port_detector.py và tools/train_cable_model.py. Giai đoạn này chỉ chạy với các xe đang ở trạng thái đỗ đúng vị trí (ALIGNED).

## 5.1. Mạng định vị cổng sạc EVPortNet

Ảnh thân xe chuẩn hóa $\mathbf{X} \in \mathbb{R}^{B \times 3 \times 128 \times 128}$ được nối thêm 2 kênh lưới tọa độ chuẩn hóa $(u, v) \in [-1, 1]^2$ (CoordConv) tạo đầu vào 5 kênh, đi qua các khối Residual kích hoạt SiLU và hợp nhất đa tỷ lệ FPN từ 8x8 lên 16x16 thành bản đồ đặc trưng $\mathbf{F}_{\text{sp}} \in \mathbb{R}^{B \times 128 \times 16 \times 16}$. Tệp mô hình xuất ra là ev_port_detector.onnx (7.97 MB).

Từ bản đồ nhiệt logit $\mathbf{H} \in \mathbb{R}^{16 \times 16}$, Spatial Soft-Argmax (DSNT) tính tọa độ tâm liên tục $(c_x, c_y)$ trên lưới $x_{i,j} = (j + 0.5)/16$, $y_{i,j} = (i + 0.5)/16$ và Attention Pooling dự đoán kích thước hộp $(b_w, b_h)$:

$$p_{i,j} = \frac{\exp(H_{i,j})}{\sum_{u=1}^{16}\sum_{v=1}^{16} \exp(H_{u,v})}, \qquad c_x = \sum_{i,j} p_{i,j}\, x_{i,j}, \qquad c_y = \sum_{i,j} p_{i,j}\, y_{i,j}$$

$$\mathbf{f}_{\text{attn}} = \sum_{i,j} p_{i,j}\, \mathbf{F}_{\text{sp}}(i, j), \qquad b_w = 0.16 + 0.42\,\sigma(w_1), \qquad b_h = 0.05 + 0.14\,\sigma(w_2)$$

Hàm make_gaussian_target tạo bản đồ nhãn Gaussian 2D ($\sigma = 0.075$) và hàm mất mát đa nhiệm kết hợp phân loại hướng đầu đuôi xe, hồi quy hộp SmoothL1, hồi quy tâm L1 và phân kỳ KL:

$$G_{i,j} = \frac{\exp\!\left(-\dfrac{(x_{i,j} - c_x^*)^2 + (y_{i,j} - c_y^*)^2}{2\sigma^2}\right)}{\sum_{u,v}\exp\!\left(-\dfrac{(x_{u,v} - c_x^*)^2 + (y_{u,v} - c_y^*)^2}{2\sigma^2}\right) + 10^{-8}}$$

$$\mathcal{L}_{\text{port}} = \mathcal{L}_{\text{CE}}(\hat{\mathbf{y}}_{\text{tail}}, y_{\text{tail}}) + 18\,\mathcal{L}_{\text{SmoothL1}}^{(\beta=0.02)}(\hat{\mathbf{b}}, \mathbf{b}^*) + 6\,\|\hat{\mathbf{c}} - \mathbf{c}^*\|_1 + 0.35\,D_{\text{KL}}(G \,\|\, p)$$

Mô hình huấn luyện trong 220 epochs (1 đến 165 dùng tăng cường mạnh, 166 đến 220 dùng tinh chỉnh trên 21 ảnh gốc nhân 4 phép đối xứng, 384 mẫu ảo mỗi epoch), kích thước lô 64, AdamW (tốc độ học 2.5e-3, weight decay 1e-4), CosineAnnealingLR (eta_min 1e-5) và cắt chuẩn gradient ở 2.0.

## 5.2. Mạng phân loại cắm giắc EVCableCNN, Distance Transform và BFS

Mảnh ảnh vùng tiếp xúc đầu giắc với cổng sạc kích thước 64x64 RGB đi qua 4 khối tích chập kết hợp BatchNorm, ReLU, MaxPool2d (số kênh 3, 24, 48, 64, 96), khối thứ 5 tích chập 96 kênh kết hợp AdaptiveAvgPool2d (2x2), tầng tuyến tính 384 xuống 96 (Dropout 0.30) xuống 2 lớp và Softmax. Tệp mô hình là ev_cable_classifier.onnx (841 KB), huấn luyện 55 epochs bằng AdamW (tốc độ học 1.2e-3, weight decay 2e-4) với hàm mất mát NLLLoss chặn dưới $10^{-7}$:

$$\mathcal{L}_{\text{cable}} = -\frac{1}{N} \sum_{n=1}^{N} \log\!\left(\max\!\left(p_{n, y_n},\; 10^{-7}\right)\right)$$

Trên mặt nạ dây sạc liên thông $M$ (khung 640x360), biến đổi khoảng cách Euclid cv2.distanceTransform hỗ trợ trích đường tâm sợi dây và BFS trắc địa từ tập điểm trụ sạc $S_{\text{EV}}$ định vị đầu giắc xa nhất (khi dây chưa chạm trụ thì chạy 2 lượt BFS tìm đường kính đồ thị để lấy hai đầu mút):

$$D(p) = \min_{q \notin M} \|p - q\|_2, \qquad p_{\text{tip}} = \arg\max_{p \in M} d_{\text{BFS}}(S_{\text{EV}}, p)$$

Trạng thái đã kết nối (CONNECTED) chỉ được xác nhận khi có đồng thời liên thông vật lý từ trụ sạc qua dây đến cổng sạc xe, không còn lộ đầu kim kim loại và xác suất dự đoán của EVCableCNN vượt ngưỡng.
