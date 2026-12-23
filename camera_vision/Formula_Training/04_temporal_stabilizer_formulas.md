# 6. Bộ lọc ổn định trạng thái và số đếm theo thời gian

Mã nguồn: core/state_stabilizer.py (lớp SlotStateStabilizer). Mỗi ô đỗ được lọc độc lập theo 3 kênh gồm trạng thái có xe (occupied), trạng thái căn chỉnh (alignment) và trạng thái dây sạc (cable_state).

## 6.1. Làm mượt trung bình trượt hàm mũ (EMA) và vùng trễ hai ngưỡng

Hàm _ema làm mượt các đại lượng đo liên tục theo thời gian:

$$\tilde{x}_t = \begin{cases} x_t & \text{nếu } t = 0 \\ (1 - \alpha)\,\tilde{x}_{t-1} + \alpha\,x_t & \text{nếu } t \ge 1 \end{cases}$$

Hệ số làm mượt áp dụng trong mã nguồn: góc lệch thân xe $\alpha = 0.35$, độ dư dung sai biên min_tol_margin $\alpha = 0.45$ (khi thiếu dùng min_boundary_dist với $\alpha = 0.35$) và xác suất cắm dây $\alpha = 0.40$.

Vùng trễ hai ngưỡng áp dụng cho hai kênh:

1. Kênh căn chỉnh (alignment): chuyển từ ALIGNED sang TILTED khi góc đã làm mượt lớn hơn hoặc bằng 22.0 độ; thoát về ALIGNED khi nhỏ hơn hoặc bằng 16.5 độ; giữ MISALIGNED nếu khoảng cách biên nhỏ hơn 2.5 điểm ảnh hoặc góc lớn hơn 44.0 độ.
2. Kênh dây sạc (cable_state): ngưỡng vào CONNECTED là xác suất phân loại lớn hơn hoặc bằng 0.62; ngưỡng giữ CONNECTED khi xe còn trong ô và dây còn chạm xe là giá trị EMA lớn hơn hoặc bằng 0.48; khi đã chốt và đứng yên, vị trí đầu cắm được neo bằng trung bình trượt trọng số 0.85 và 0.15 trong bán kính 42 điểm ảnh.

## 6.2. Bỏ phiếu đa số cửa sổ trượt, thời gian giữ tối thiểu và đóng băng chuyển động

Trên cửa sổ trượt độ dài $W$, gọi $V(s) = \sum_{k=1}^{|W|} \mathbb{I}(s_k = s)$ là số phiếu tán thành, $S(s)$ là chuỗi liên tiếp gần nhất và $t_{\text{last}}$ là mốc đổi gần nhất. Trạng thái mới $s^*$ chỉ được chốt khi:

$$(t - t_{\text{last}} \ge T_{\text{dwell}}) \;\land\; \Big( S(s^*) \ge S_{\text{req}} \;\lor\; \big(|W| = W_{\max} \land V(s^*) \ge V_{\min}\big) \Big)$$

| Kênh chuyển trạng thái | Cửa sổ $W_{\max}$ | Chuỗi $S_{\text{req}}$ | Ngưỡng đa số $V_{\min}$ | Thời gian giữ $T_{\text{dwell}}$ |
|---|---|---|---|---|
| Vào có xe | 6 | 3 | $\max(3, \operatorname{round}(0.67\,W))$ | 0.25 giây |
| Thoát xe | 6 | 4 | $\max(4, \operatorname{round}(0.80\,W))$ | 0.45 giây |
| Đổi trạng thái lệch vạch | 7 | 4 | $\max(4, \operatorname{round}(0.70\,W))$ | 0.45 giây |
| Cắm dây sạc | 6 | 3 | $\max(3, \operatorname{round}(0.67\,W))$ | 0.25 giây |
| Rút dây sạc | 6 | 5 | $\max(5, \operatorname{round}(0.80\,W))$ | 0.55 giây |
| Chuyển trạng thái dây khác | 6 | 3 | $\max(3, \operatorname{round}(0.67\,W))$ | 0.30 giây |

Khi tỷ lệ điểm ảnh biến thiên giữa hai khung hình $r_{\text{motion}} > 0.055$ (5.5%), bộ lọc đóng băng trạng thái đang chốt để tránh sai số khi có bàn tay hoặc xe đang chạy. Bộ lọc thoát trạng thái chuyển động khi $r_{\text{motion}} < 0.030$ (3.0%), chờ ổn định thêm 0.35 giây (trần đóng băng tối đa 2.5 giây). Trước khi chốt mới trạng thái CONNECTED, đầu giắc phải đứng yên (dịch chuyển không quá 12 điểm ảnh với $r_{\text{motion}} \le 4.5\%$) liên tục ít nhất 3 khung hình và kéo dài ít nhất 0.22 giây; ký hiệu OSD được giữ đệm thêm 0.35 giây.
