# 3. Định vị 4 ô đỗ, 2 trụ sạc và tối ưu hình học

Mã nguồn: core/ai_detector.py (tọa độ quy chuẩn trên khung hình 1920 x 1080).

## 3.1. Lọc màu HSV và điều kiện ứng viên ô đỗ

Hệ thống tách nền bàn gỗ nâu đỏ khỏi vùng giấy và phát hiện nét mực xanh chữ P để sắp xếp thứ tự 4 đỉnh tứ giác [TL, BL, BR, TR] qua hàm order_quad_corners:

1. Ngưỡng nét mực xanh chữ P: $85 \le H \le 138$, $S \ge 45$, $V \le 215$.
2. Ngưỡng mặt bàn gỗ nâu đỏ cần loại bỏ: $((H \le 19 \lor H \ge 160) \land S \ge 35) \lor (H \le 35 \land S \ge 75)$.
3. Điều kiện hình học ứng viên: $20.000 \le \text{Area} \le 150.000\;\text{px}^2$, $120 \le W, H \le 500\;\text{px}$ và $\max(W, H) / \min(W, H) \le 2.5$.

## 3.2. Khớp 4 đường thẳng cạnh và giải giao điểm Cramer

Sau khi cắt bỏ 15% đoạn cong ở góc, từng cạnh contour có $M$ điểm $(x_m, y_m)$ được khớp đường thẳng bằng hàm cv2.fitLine theo chuẩn khoảng cách Euclid (cv2.DIST_L2):

$$\min_{(a, b, c),\; a^2 + b^2 = 1} \sum_{m=1}^{M} (a x_m + b y_m - c)^2$$

Từ vector chỉ phương đơn vị $(v_x, v_y)$ và điểm đi qua $(x_0, y_0)$, phương trình $a_i x + b_i y = c_i$ và giao điểm hai cạnh kề (trong hàm line_intersection với điều kiện không song song $|\det| \ge 0.03$) được tính bằng quy tắc Cramer:

$$a_i = v_{y,i}, \qquad b_i = -v_{x,i}, \qquad c_i = v_{y,i} x_i - v_{x,i} y_i$$

$$\det = a_1 b_2 - a_2 b_1, \qquad x = \frac{c_1 b_2 - c_2 b_1}{\det}, \qquad y = \frac{a_1 c_2 - a_2 c_1}{\det}$$

## 3.3. Tinh chỉnh cạnh bằng Sobel 16-bit, giới hạn góc nhọn và hậu kiểm 4 ô

Trong hàm fast_vectorized_edge_optimizer, mỗi cạnh đi qua hai đỉnh $\mathbf{p}_1, \mathbf{p}_2$ có trung điểm $\mathbf{m} = \frac{1}{2}(\mathbf{p}_1 + \mathbf{p}_2)$, vector chỉ phương $\mathbf{v}_{\text{dir}}$ và pháp tuyến hướng ra ngoài $\mathbf{n}_{\text{out}}$ (kiểm tra theo tâm tứ giác $\mathbf{c}_{\text{quad}}$):

$$\mathbf{v}_{\text{dir}} = \frac{\mathbf{p}_2 - \mathbf{p}_1}{\|\mathbf{p}_2 - \mathbf{p}_1\|_2 + 10^{-6}}, \qquad \mathbf{n}_{\text{out}} = \begin{cases} (-v_y, v_x) & \text{nếu } (\mathbf{m} - \mathbf{c}_{\text{quad}}) \cdot (-v_y, v_x) \ge 0 \\ (v_y, -v_x) & \text{ngược lại} \end{cases}$$

Thuật toán quét lưới góc xoay $\Delta\alpha \in [-2.5^\circ, +2.5^\circ]$ và độ dịch pháp tuyến $\delta \in [-4.0, +14.0]\;\text{px}$ (37 mức) trên 29 điểm lấy mẫu $s_j = (t_j - 0.5)\|\mathbf{p}_2 - \mathbf{p}_1\|_2$ với $t_j \in [0.08, 0.92]$:

$$\mathbf{v}_r = R(\Delta\alpha)\,\mathbf{v}_{\text{dir}}, \qquad \mathbf{n}_r = R(\Delta\alpha)\,\mathbf{n}_{\text{out}}, \qquad \mathbf{p}(s_j, \delta) = \mathbf{m} + s_j\,\mathbf{v}_r + \delta\,\mathbf{n}_r$$

Điểm số mỗi vị trí kết hợp giá trị biên Sobel 16-bit với phân vị thứ 25 (chỉ số 7 trong 29 điểm) để hai đầu cạnh cùng khớp đường kẻ. Nếu giao điểm giải tích $\mathbf{p}_{\text{int}}$ lệch khỏi đỉnh tham chiếu $\mathbf{p}_{\text{ref}}$ quá 35.0 điểm ảnh, tọa độ được giới hạn về bán kính 25.0 điểm ảnh:

$$\mathbf{p}_{\text{clamped}} = \mathbf{p}_{\text{ref}} + 25 \cdot \frac{\mathbf{p}_{\text{int}} - \mathbf{p}_{\text{ref}}}{\|\mathbf{p}_{\text{int}} - \mathbf{p}_{\text{ref}}\|_2} \qquad \text{khi } \|\mathbf{p}_{\text{int}} - \mathbf{p}_{\text{ref}}\|_2 > 35.0$$

Hàm evaluate_slot_enclosure kiểm tra độ lồi ($\text{Area}/\text{Area}_{\text{hull}} \ge 0.94$) và tỷ lệ phủ mực dọc 31 điểm mẫu mỗi cạnh (tối thiểu 0.60, trung bình 0.72, từng đoạn đầu giữa cuối tối thiểu 0.45). Sau đó validate_slots_group_consistency xác nhận đủ đúng 4 ô có diện tích trong khoảng 0.50 đến 1.55 lần trung vị và chiều cao trong khoảng 0.72 đến 1.32 lần trung vị trước khi khóa tọa độ cùng 2 trụ sạc EV.
