# 4. Nhận diện xe, phân đoạn màu và đánh giá lệch vạch

Mã nguồn: core/car_detector.py và tools/train_car_model_gpu.py.

## 4.1. Kiến trúc và huấn luyện mạng phân loại EVVisionCNN

Ảnh cắt từng ô đỗ đưa về kích thước $\mathbf{X} \in \mathbb{R}^{B \times 3 \times 32 \times 32}$ và suy luận theo lô qua tệp ev_car_classifier.onnx (479 KB). Mạng gồm 3 khối Conv2d (3x3, padding 1), BatchNorm2d, ReLU và MaxPool2d (2x2) với số kênh tăng từ 3 lên 32, 64 và 64, sau đó duỗi phẳng 1024 qua tầng ẩn 64 (Dropout 0.2) xuống 2 lớp (0 là ô trống, 1 là có xe) và chuẩn hóa Softmax:

$$Y_{c,u,v} = \sum_{k=1}^{C_{\text{in}}} \sum_{p=-1}^{1} \sum_{q=-1}^{1} W_{c,k,p,q}\, X_{k,u+p,v+q} + b_c$$

$$\operatorname{BN}(x) = \gamma \frac{x - \mu_B}{\sqrt{\sigma_B^2 + \varepsilon}} + \beta, \qquad P(y = k \mid \mathbf{z}) = \frac{e^{z_k}}{e^{z_0} + e^{z_1}}$$

Hàm train_gpu huấn luyện bằng hàm mất mát Cross-Entropy, bộ tối ưu AdamW ($\eta_0 = 10^{-3}$, weight decay $\lambda = 10^{-4}$, kích thước lô 64, 1000 epochs) và lịch giảm tốc độ học Cosine Annealing:

$$\mathcal{L}_{\text{CE}} = -\frac{1}{N} \sum_{n=1}^{N} \log P(y_n \mid \mathbf{x}_n), \qquad \theta_{t+1} = \theta_t - \eta_t \left(\frac{\hat{m}_t}{\sqrt{\hat{v}_t} + \varepsilon} + \lambda \theta_t\right)$$

$$\eta_t = \eta_{\min} + \frac{1}{2}(\eta_0 - \eta_{\min})\left(1 + \cos\!\left(\frac{\pi t}{T_{\max}}\right)\right)$$

## 4.2. Phân đoạn thân xe đa không gian màu và góc lệch PCA Moments

Trong vùng co của mỗi ô đỗ, màu nền giấy trung vị $(a_{\text{bg}}, b_{\text{bg}})$ được ước lượng trên 25% điểm sáng nhất trong không gian CIELAB. Độ lệch sắc độ $L_1$ dùng để tách thân xe khỏi nền (ngưỡng tách thân xe lớn hơn 20; bóng đổ đèn có độ lệch nhỏ hơn hoặc bằng 9 đến 12 bị loại bỏ):

$$\Delta C_{\text{LAB}}(x, y) = |a(x, y) - a_{\text{bg}}| + |b(x, y) - b_{\text{bg}}|$$

Từ đường bao thân xe chính $\Omega$, các mô-men trung tâm bậc 2 và hai trị riêng của ma trận hiệp phương sai hình học xác định trục chính thân xe khi $\lambda_1 > 1.25\,\lambda_2$:

$$\mu_{pq} = \sum_{(x, y) \in \Omega} (x - \bar{x})^p (y - \bar{y})^q, \qquad \lambda_{1,2} = \frac{\mu_{20} + \mu_{02} \pm \sqrt{(\mu_{20} - \mu_{02})^2 + 4\mu_{11}^2}}{2}$$

$$\theta_{\text{car}} = \frac{1}{2}\operatorname{atan2}(2\mu_{11},\; \mu_{20} - \mu_{02}) \cdot \frac{180^\circ}{\pi}, \qquad r_{\text{PCA}} = \sqrt{\frac{\lambda_1}{\max(\lambda_2, 10^{-6})}}$$

Độ lệch góc so với trục dọc ô đỗ $\theta_{\text{slot}}$ chuẩn hóa về đoạn từ 0 đến 90 độ:

$$\Delta\theta_0 = |\theta_{\text{car}} - \theta_{\text{slot}}| \bmod 180^\circ, \qquad \Delta\theta = \min(\Delta\theta_0,\; 180^\circ - \Delta\theta_0)$$

## 4.3. Dung sai biên động và khoảng cách biên có dấu

Dung sai từng cạnh tỷ lệ với chiều dài $L_{\text{slot}}$ và chiều rộng $W_{\text{slot}}$ của ô đỗ, riêng cạnh trước có bù góc xiên phối cảnh $\varphi_{\text{slant}}$ cho hai ô biên ($k_{\text{front}} = 0.095$ khi xe thẳng và $0.075$ khi xe chéo):

$$\text{tol}_{\text{front}} = k_{\text{front}} \cdot L_{\text{slot}} + \begin{cases} 0.38 \cdot W_{\text{car}} \cdot \sin\varphi_{\text{slant}} & \text{nếu } \Delta\theta \le 38^\circ \lor r < 1.40 \\ 0 & \text{ngược lại} \end{cases}$$

$$\text{tol}_{\text{rear}} = 0.060\,L_{\text{slot}}, \qquad \text{tol}_{\text{side}} = 0.060\,W_{\text{slot}}, \qquad \text{tol}_{\text{offset}} = 0.780 \cdot \frac{W_{\text{slot}}}{2}$$

Với mỗi điểm thân xe $\mathbf{p}$ và 4 cạnh $e \in \{0, 1, 2, 3\}$ có đỉnh gốc $\mathbf{v}_{1,e}$ và pháp tuyến hướng ra ngoài $\mathbf{n}_e$, khoảng cách có dấu và độ dư dung sai được tính trong hàm _eval_points_margin_vec:

$$d_{\text{out}}(\mathbf{p}, e) = (\mathbf{p} - \mathbf{v}_{1,e}) \cdot \mathbf{n}_e, \qquad \operatorname{margin}(\mathbf{p}, e) = \text{tol}_e - d_{\text{out}}(\mathbf{p}, e)$$

Xe được gán nhãn lệch vạch (MISALIGNED) khi có điểm có độ dư âm, hoặc lệch tâm ngang $d_\perp > \text{tol}_{\text{offset}}$, hoặc $\Delta\theta > 48^\circ$. Xe gán nhãn đỗ chéo (TILTED) khi không vi phạm biên nhưng $\Delta\theta \ge 20^\circ$ và tỷ lệ trục $r \ge 1.30$. Các trường hợp còn lại là đỗ đúng (ALIGNED).

Công thức tính car_slot_iou, car_in_slot_ratio, phép chiếu BEV Homography và điểm tin cậy det_score nằm ở tệp [05_iou_and_cardinality_evaluation.md](./05_iou_and_cardinality_evaluation.md).
