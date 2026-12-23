# 1. Chỉ số IoU và đánh giá định vị

## 1.1. Định nghĩa IoU ở mức điểm ảnh, hộp bao và đa giác

Với hai vùng biểu diễn $A$ (dự đoán) và $B$ (tham chiếu hoặc nhãn chuẩn), chỉ số IoU (Intersection over Union) bằng tỷ số giữa lực lượng phần giao và lực lượng phần hợp:

$$\operatorname{IoU}(A, B) = \frac{|A \cap B|}{|A \cup B|} = \frac{|A \cap B|}{|A| + |B| - |A \cap B|} \in [0, 1]$$

Giá trị $\operatorname{IoU} = 1$ khi hai vùng trùng khít hoàn toàn và bằng $0$ khi không giao nhau.

Đối với hai hộp bao trục thẳng $B_p = (x_1^p, y_1^p, x_2^p, y_2^p)$ và $B_g = (x_1^g, y_1^g, x_2^g, y_2^g)$, chiều rộng giao, chiều cao giao và IoU được tính như sau:

$$w_{\text{inter}} = \max\!\big(0,\; \min(x_2^p, x_2^g) - \max(x_1^p, x_1^g)\big)$$

$$h_{\text{inter}} = \max\!\big(0,\; \min(y_2^p, y_2^g) - \max(y_1^p, y_1^g)\big)$$

$$\operatorname{IoU}(B_p, B_g) = \frac{w_{\text{inter}} \cdot h_{\text{inter}}}{\operatorname{Area}(B_p) + \operatorname{Area}(B_g) - w_{\text{inter}} \cdot h_{\text{inter}}}$$

Trên hệ thống camera cố định nhìn xiên xuống 4 ô đỗ, hai ô ngoài cùng (ô 1 và ô 4) bị nghiêng góc phối cảnh khoảng 18 đến 20 độ. Nếu dùng hộp bao trục thẳng để tính IoU thì hộp sẽ ôm thêm các góc nền trống làm giảm độ chính xác. Vì vậy hệ thống tính Mask IoU bằng cách đếm số điểm ảnh trên mặt nạ nhị phân hoặc tính Polygon IoU trực tiếp trên tứ giác lồi bằng thuật toán cắt đa giác Sutherland-Hodgman.

## 1.2. Cách tính IoU trong mô-đun nhận diện xe và phép chiếu phối cảnh BEV

Trong hàm detect_slots_occupancy của tệp core/car_detector.py, sau khi phân đoạn được mặt nạ thân xe $M_{\text{car}}$ và mặt nạ ô đỗ $M_{\text{slot}}$ trên vùng ROI cục bộ, hệ thống tính đồng thời hai chỉ số:

$$\operatorname{IoU}_{\text{car-slot}} = \frac{|M_{\text{car}} \cap M_{\text{slot}}|}{\max(1,\; |M_{\text{car}} \cup M_{\text{slot}}|)}, \qquad \operatorname{IoC} = \frac{|M_{\text{car}} \cap M_{\text{slot}}|}{\max(1,\; |M_{\text{car}}|)}$$

Hai chỉ số này có ý nghĩa khác nhau:

1. Tỷ lệ thân xe nằm trong ô ($\operatorname{IoC}$, biến car_in_slot_ratio) đo tỷ lệ diện tích thân xe nằm gọn bên trong ranh giới ô đỗ. Khi xe đỗ đúng vị trí, $\operatorname{IoC}$ nằm trong khoảng 0.95 đến 1.00. Khi đầu xe hoặc sườn xe vượt vạch, giá trị này giảm tương ứng theo phần diện tích nhô ra ngoài.
2. Chỉ số IoU giữa thân xe và ô đỗ ($\operatorname{IoU}_{\text{car-slot}}$, biến car_slot_iou) đo mức độ chiếm dụng diện tích của xe trên toàn bộ hợp vùng xe và ô. Do ô đỗ luôn lớn hơn thân xe để chừa khoảng trống hai bên và đầu đuôi, một xe đỗ chuẩn giữa ô có $\operatorname{IoU}_{\text{car-slot}}$ khoảng 0.35 đến 0.65 thay vì tiến gần 1.0.
3. Chỉ số $\operatorname{IoC}$ được đưa vào công thức điểm tin cậy phát hiện hiệu chuẩn (det_score) cùng xác suất phân loại $p_{\text{cnn}}$, độ đặc mặt nạ trên mặt phẳng phẳng $q_{\text{fill}}$ và độ phù hợp tỷ lệ dài rộng $q_{\text{aspect}}$:

$$s_{\text{det}} = \operatorname{clip}\!\Big(0.42\min(0.98, p_{\text{cnn}}) + 0.30\,q_{\text{fill}} + 0.16\,q_{\text{aspect}} + 0.12\min(1.0, \operatorname{IoC}),\; 0.50,\; 0.97\Big)$$

Để khung bao thân xe ôm sát đối tượng ở cả hai ô biên nghiêng, hệ thống dùng ma trận biến đổi phối cảnh $H_{\text{bev}}$ chiếu vùng ô đỗ lên mặt phẳng nhìn thẳng từ trên xuống (Bird's-Eye View, kích thước vùng ô 160x214 điểm ảnh, khung mở rộng 208x300 điểm ảnh), tìm hình chữ nhật bao thân xe trên mặt phẳng này rồi chiếu ngược 4 đỉnh qua $H_{\text{bev}}^{-1}$ để thu được tứ giác bao xe car_quad.

## 1.3. Đánh giá định vị ngoại tuyến theo nhãn chuẩn

Trên tập kiểm thử có $M$ mẫu gán nhãn chuẩn (Ground Truth), chất lượng định vị được tính qua giá trị IoU trung bình ($\operatorname{mIoU}$) và tỷ lệ mẫu đạt ngưỡng $\tau$:

$$\operatorname{mIoU} = \frac{1}{M} \sum_{m=1}^{M} \operatorname{IoU}_m, \qquad R_{\text{IoU}}(\tau) = \frac{1}{M} \sum_{m=1}^{M} \mathbb{I}(\operatorname{IoU}_m \ge \tau) \times 100\%$$

| Đối tượng đánh giá | Mô-đun xử lý | Dạng hình học so sánh | Ngưỡng $\tau$ | Ghi chú đánh giá |
|---|---|---|---|---|
| 4 ô đỗ xe | core/ai_detector.py | Tứ giác 4 đỉnh (Polygon IoU) | $\ge 0.85$ | Yêu cầu khớp sát vạch kẻ để không sai lệch kiểm tra lấn biên |
| 2 trụ sạc EV | core/ai_detector.py | Tứ giác 4 đỉnh (Polygon IoU) | $\ge 0.75$ | Đảm bảo vùng gốc trụ sạc chính xác cho tìm kiếm đường dây |
| Thân xe đỗ | core/car_detector.py | Tứ giác car_quad hoặc Mask IoU | 0.50 và 0.75 | Dùng tứ giác BEV thay hộp trục thẳng để tránh sai số ở ô biên |
| Cổng sạc xe | EVPortNet | Hộp chuẩn hóa $(c_x, c_y, b_w, b_h)$ | $\ge 0.50$ | Đánh giá kèm sai số tâm Euclid $e_{\text{center}}$ do cổng sạc nhỏ |

Đối với mạng định vị cổng sạc EVPortNet, vì cổng sạc có diện tích nhỏ trên ảnh 128x128 nên độ dịch tâm vài điểm ảnh đã làm giảm mạnh Box IoU. Trong tools/train_port_detector.py, sai số tâm Euclid được tính song song trên khung tham chiếu 180x200 điểm ảnh:

$$e_{\text{center}} = \sqrt{\big(180\,(\hat{c}_x - c_x^*)\big)^2 + \big(200\,(\hat{c}_y - c_y^*)\big)^2}$$

## 1.4. Giới hạn của IoU và lý do kết hợp khoảng cách biên có dấu

Chỉ số IoU đánh giá tỷ lệ diện tích tổng thể nên không phân biệt được hướng vượt biên (nhô ở cạnh trước vốn có dung sai phối cảnh 9.5% chiều dài ô hay đè vạch cạnh sườn chỉ có dung sai 6.0% chiều rộng ô). Khi đầu xe vượt ngưỡng khoảng 10 đến 15 điểm ảnh, diện tích ngoài ô chỉ chiếm 3% đến 5% thân xe nên khó đặt một ngưỡng IoU cố định để kết luận đỗ lệch vạch. Do đó hệ thống dùng IoU và $\operatorname{IoC}$ để đo độ khớp vị trí và độ bao phủ, còn quyết định lệch vạch (MISALIGNED) sử dụng khoảng cách biên có dấu kết hợp góc lệch thân xe.

# 2. Đánh giá Cardinality và đánh giá kết hợp IoU với Cardinality

## 2.1. Khái niệm Cardinality và phân loại lỗi đếm

Cardinality là lực lượng (số phần tử) của tập đối tượng cần nhận diện trên mỗi khung hình. Xét chuỗi kiểm thử gồm $K$ khung hình, tại khung hình thứ $k$ gọi $Y_k$ là tập đối tượng thực tế có số lượng $N_k = |Y_k|$ và $\hat{Y}_k$ là tập đối tượng hệ thống phát hiện có số lượng $\hat{N}_k = |\hat{Y}_k|$. Sai số số lượng tại khung hình $k$ là:

$$e_{\text{card}}^{(k)} = \hat{N}_k - N_k, \qquad |e_{\text{card}}^{(k)}| = |\hat{N}_k - N_k|$$

Lỗi đếm gồm hai trường hợp:

1. Đếm dư (Over-counting, $\hat{N}_k > N_k$): sinh ra phát hiện giả (FP) do bóng đổ đèn bàn trên giấy, mực xanh chữ P ở ô trống, viền đen ô đỗ, phản chiếu màu xanh trên thân xe bị nhận nhầm thành dây sạc, hoặc đầu giắc đặt sát xe chưa cắm đã bị gán nhãn đã kết nối.
2. Đếm thiếu (Under-counting, $\hat{N}_k < N_k$): bỏ sót đối tượng thật (FN) do xe màu sáng hoặc nâu gần màu nền, bàn tay người che khuất tạm thời khi cắm dây, hoặc đoạn dây sạc bị chói sáng làm đứt mặt nạ liên thông.

## 2.2. Các chỉ số định lượng đánh giá Cardinality

Sai số tuyệt đối trung bình ($\operatorname{MAE}_{\text{card}}$) đo độ lệch số lượng trung bình theo đơn vị đối tượng trên mỗi khung hình, còn căn bậc hai sai số toàn phương trung bình ($\operatorname{RMSE}_{\text{card}}$) phạt nặng hơn các khung hình bị lệch đồng loạt nhiều ô (chẳng hạn khi camera bị che khuất):

$$\operatorname{MAE}_{\text{card}} = \frac{1}{K} \sum_{k=1}^{K} |\hat{N}_k - N_k|, \qquad \operatorname{RMSE}_{\text{card}} = \sqrt{\frac{1}{K} \sum_{k=1}^{K} (\hat{N}_k - N_k)^2}$$

Tỷ lệ đếm chính xác tuyệt đối ($\operatorname{ECA}$) đo phần trăm khung hình đếm đúng hoàn toàn không sai đối tượng nào, và độ chính xác lực lượng chuẩn hóa ($\operatorname{Acc}_{\text{card}}$) đưa sai số về thang từ 0 đến 1 để so sánh giữa các bài toán khác quy mô:

$$\operatorname{ECA} = \frac{1}{K} \sum_{k=1}^{K} \mathbb{I}(\hat{N}_k = N_k) \times 100\%, \qquad \operatorname{Acc}_{\text{card}} = 1 - \frac{\sum_{k=1}^{K} |\hat{N}_k - N_k|}{\sum_{k=1}^{K} \max(N_k, \hat{N}_k, 1)}$$

Độ lệch có dấu ($\operatorname{Bias}_{\text{card}}$), tỷ lệ đếm dư ($R_{\text{over}}$) và tỷ lệ đếm thiếu ($R_{\text{under}}$) cho biết xu hướng lệch để hiệu chỉnh ngưỡng lọc:

$$\operatorname{Bias}_{\text{card}} = \frac{1}{K} \sum_{k=1}^{K} (\hat{N}_k - N_k), \qquad R_{\text{over}} = \frac{1}{K} \sum_{k=1}^{K} \mathbb{I}(\hat{N}_k > N_k), \qquad R_{\text{under}} = \frac{1}{K} \sum_{k=1}^{K} \mathbb{I}(\hat{N}_k < N_k)$$

Khi $\operatorname{Bias}_{\text{card}} > 0$ hệ thống thiên về báo giả và cần tăng độ chặt bộ lọc nhiễu; khi $\operatorname{Bias}_{\text{card}} < 0$ hệ thống thiên về bỏ sót và cần rà soát phân đoạn màu hoặc dữ liệu huấn luyện.

Tỷ lệ dao động số đếm theo thời gian ($\operatorname{CFR}$) đo trên chuỗi video cảnh tĩnh ($N_k$ không đổi) nhằm kiểm tra hiệu quả của bộ lọc ổn định trạng thái:

$$\operatorname{CFR} = \frac{1}{K - 1} \sum_{k=2}^{K} \mathbb{I}(\hat{N}_k \ne \hat{N}_{k-1})$$

## 2.3. Bốn tầng ràng buộc Cardinality trong hệ thống

Các số đếm trong hệ thống luôn tuân theo ràng buộc thứ bậc và bảo toàn tổng số ô đỗ:

$$0 \le \hat{N}_{\text{conn}} \le \hat{N}_{\text{port}} \le \hat{N}_{\text{aligned}} \le \hat{N}_{\text{car}} \le N_{\text{slot}} = 4$$

$$\hat{N}_{\text{car}} = \hat{N}_{\text{aligned}} + \hat{N}_{\text{tilted}} + \hat{N}_{\text{misaligned}}, \qquad \hat{N}_{\text{car}} + \hat{N}_{\text{empty}} = 4$$

| Tầng xử lý | Số đếm cần kiểm soát | Miền hợp lệ | Cơ chế kiểm soát trong mã nguồn |
|---|---|---|---|
| 1. Hạ tầng tĩnh | Số ô đỗ và số trụ sạc | $N_{\text{slot}} = 4$, $N_{\text{charger}} = 2$ | Hàm validate_slots_group_consistency chỉ chốt khi tìm đủ đúng 4 tứ giác có tỷ lệ diện tích trong đoạn 0.50 đến 1.55 và chiều cao trong đoạn 0.72 đến 1.32 so với trung vị; khi bị che khuất làm thiếu ô thì báo cảnh báo thay vì sinh ô giả. |
| 2. Lấp đầy ô đỗ | Số xe đang đỗ $N_{\text{car}}$ | 0, 1, 2, 3 hoặc 4 | Kết hợp mạng EVVisionCNN, phân đoạn CIELAB, lọc chữ P, lọc bóng đổ mềm và lọc viền đen; tỷ lệ lấp đầy tính bằng $\hat{N}_{\text{car}} / 4$. |
| 3. Cổng và dây sạc | $N_{\text{port}}$ và $N_{\text{conn}}$ | $0 \le N_{\text{conn}} \le N_{\text{port}} \le N_{\text{aligned}}$ | Hàm verify_car_connections chỉ chạy trên tập xe đỗ đúng vị trí; loại phản chiếu xanh trên thân xe (phủ từ 55% thân xe trở lên hoặc phần ngoài xe dưới 24 điểm ảnh); ghép cặp 1-1 từ trụ sạc qua BFS, EVCableCNN và kiểm tra biến mất đầu kim. |
| 4. Chuỗi thời gian | Số đếm $\hat{N}_t$ theo khung hình | $\operatorname{CFR}$ tiến về 0 ở cảnh tĩnh | Lớp SlotStateStabilizer dùng EMA, trễ hai ngưỡng, bỏ phiếu đa số bất đối xứng (ngưỡng thoát 0.80 lần cửa sổ, thời gian giữ 0.45 đến 0.55 giây) và đóng băng khi có chuyển động vượt 5.5%. |

## 2.4. Khung đánh giá kết hợp IoU và Cardinality theo phân rã GOSPA

Nếu đánh giá đếm số lượng độc lập với vị trí sẽ gặp hiện tượng triệt tiêu sai số: ví dụ bỏ sót 1 xe ở ô 2 ($\text{FN} = 1$) nhưng báo giả 1 xe ở ô 3 ($\text{FP} = 1$) thì tổng số xe vẫn bằng thực tế ($e_{\text{card}} = 0$) dù kết quả nhận diện sai. Để giải quyết, hệ thống ghép cặp 1-1 tối ưu $\mathcal{M}_k$ giữa tập dự đoán $\hat{Y}_k$ và nhãn chuẩn $Y_k$ theo điều kiện $\operatorname{IoU}(\hat{y}_i, y_j) \ge \tau$ (dùng thuật toán Hungarian hoặc ghép tham lam theo độ tin cậy giảm dần):

$$\text{TP}_k = |\mathcal{M}_k|, \qquad \text{FP}_k = |\hat{Y}_k| - |\mathcal{M}_k|, \qquad \text{FN}_k = |Y_k| - |\mathcal{M}_k|$$

$$\operatorname{Precision} = \frac{\sum_{k=1}^{K} \text{TP}_k}{\sum_{k=1}^{K} (\text{TP}_k + \text{FP}_k)}, \qquad \operatorname{Recall} = \frac{\sum_{k=1}^{K} \text{TP}_k}{\sum_{k=1}^{K} (\text{TP}_k + \text{FN}_k)}, \qquad F_1 = \frac{2 \cdot \operatorname{Precision} \cdot \operatorname{Recall}}{\operatorname{Precision} + \operatorname{Recall}}$$

Áp dụng cấu trúc thước đo GOSPA với ngưỡng phạt cắt $c = 1 - \tau \in (0, 1)$, sai số tổng hợp của khung hình $k$ tách thành hai thành phần rõ ràng là sai số định vị theo IoU và thành phần phạt sai số lực lượng:

$$D_{\text{total}}(\hat{Y}_k, Y_k) = \sum_{(i,j) \in \mathcal{M}_k} \big(1 - \operatorname{IoU}(\hat{y}_i, y_j)\big) + \frac{c}{2}\big(\text{FP}_k + \text{FN}_k\big)$$

Mối liên hệ giữa sai số đếm thuần và tổng lỗi phát hiện thể hiện qua bất đẳng thức:

$$|e_{\text{card}}^{(k)}| = |\hat{N}_k - N_k| = |\text{FP}_k - \text{FN}_k| \le \text{FP}_k + \text{FN}_k$$

Khi xảy ra triệt tiêu dấu ($\text{FP}_k = \text{FN}_k > 0$), sai số đếm thuần bằng 0 nhưng thành phần phạt trong $D_{\text{total}}$ vẫn bằng $c \cdot \text{FP}_k > 0$. Một khung hình chỉ đạt kết quả tốt khi đồng thời có $\operatorname{mIoU}$ cao và $\text{FP}_k = \text{FN}_k = 0$.

| Bài toán con | Chỉ số định vị (IoU) | Chỉ số lực lượng (Cardinality) | Chỉ số tổng hợp |
|---|---|---|---|
| Định vị 4 ô đỗ và 2 trụ sạc | $\operatorname{mIoU}_{\text{slot}}$, $\operatorname{mIoU}_{\text{charger}}$, $R_{\text{IoU}}(0.85)$ | $\operatorname{ECA}$ ($N=4$ ô, $N=2$ trụ), $\operatorname{MAE}_{\text{card}}$ | $D_{\text{total}}$ |
| Nhận diện và bao thân xe | $\operatorname{mIoU}_{\text{car}}$, $R_{\text{IoU}}(0.50)$, $R_{\text{IoU}}(0.75)$, trung bình $\operatorname{IoC}$ | $\operatorname{MAE}_{\text{card}}$, $\operatorname{RMSE}_{\text{card}}$, $\operatorname{ECA}$, $\operatorname{Bias}_{\text{card}}$ | Precision, Recall, $F_1$, $D_{\text{total}}$ |
| Định vị cổng sạc (EVPortNet) | $\operatorname{mIoU}_{\text{port}}$, $R_{\text{IoU}}(0.50)$, trung bình $e_{\text{center}}$ | $\operatorname{ECA}$ ($N_{\text{port}} = N_{\text{aligned}}$), $R_{\text{under}}$ | $D_{\text{total}}$ |
| Xác nhận cắm dây sạc | Độ chồng lấn vùng đầu giắc với vùng cổng sạc | $\operatorname{MAE}_{\text{card}}$, $\operatorname{ECA}$ ($N_{\text{conn}}$), $R_{\text{over}}$, $R_{\text{under}}$ | $F_1$, $\operatorname{CFR}$ (trước và sau lọc) |
