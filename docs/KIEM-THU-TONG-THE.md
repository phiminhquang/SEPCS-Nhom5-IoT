# Kiểm thử tổng thể SEPCS

Chuẩn bị một lần trước khi kiểm tra với dữ liệu và thiết bị thật.

1. Cài Node.js 22 trở lên, Yarn 1.22.22 và chạy `yarn install --frozen-lockfile` ở thư mục gốc.
2. Chạy `yarn auth:keys`, chép các khóa vào `.env` riêng, điền cấu hình Supabase và MQTT hiện có. Node và Python cũng đọc file `cloud_hub/.env.local` cũ nếu bạn giữ lại.
3. Chạy `yarn setup`, rồi chạy toàn bộ `database/INSTALL.sql` trong Supabase SQL Editor. File đã gồm schema gốc và migration 001 đến 008. `yarn doctor` kiểm tra cấu hình cục bộ nhưng không tự áp dụng migration lên database.
4. Trong Supabase Authentication, đặt Site URL bằng CLIENT_ORIGIN và thêm `CLIENT_ORIGIN/auth/callback` vào Redirect URLs.
5. Dùng tài khoản admin đã có. Nếu database mới chưa có admin, sau khi đăng ký tài khoản hãy dùng SQL Editor để gán role admin cho đúng hồ sơ của bạn. Ứng dụng không tự cấp admin cho tài khoản đăng ký mới.
6. Chép model Camera từ gói gốc vào `camera_vision/models` và cấu hình camera theo mô hình đang dùng.

Web và API chạy cùng một tiến trình.

```bash
yarn dev
```

Mở http://127.0.0.1:3001. Khi kiểm tra cùng phần cứng, chạy thêm Python Hub và Camera trong các terminal ở cùng thư mục dự án.

```bash
yarn start:hub
yarn start:camera
```

Dùng bảng sau để kiểm tra theo từng vai trò.

| Phạm vi | Kết quả cần thấy |
| --- | --- |
| Khách | Xem được bốn ô và sơ đồ. Không có dữ liệu thì hiển thị chưa trực tuyến. Các trang cá nhân yêu cầu đăng nhập. |
| Tài khoản | Reload trang vẫn giữ phiên qua cookie HttpOnly. Đăng xuất thu hồi JWT của phiên. Có thể xem và thu hồi các phiên trong hồ sơ. Đăng ký nhận email xác nhận, đăng nhập, quên mật khẩu và đổi mật khẩu qua callback. Token không còn trên URL sau xử lý. |
| Đặt chỗ | Một người giữ tối đa một ô. Tài khoản khác không thể giành hoặc hủy chỗ của người đang giữ. Chỗ hết hạn sau 5 phút. |
| Phiên cá nhân | Mở phiên khi thiết bị xác nhận có xe và đủ điều kiện hiện có trong firmware. Cùng mã yêu cầu không tạo thêm phiên hoặc gửi thêm lệnh. |
| Thiết bị | PUBLISHED thể hiện broker nhận bản tin. Kiểm tra trạng thái và công suất từ telemetry để xác định đang sạc hay đã dừng. |
| Kết thúc phiên | Chỉ đóng phiên qua UI khi xe đã rời ô, công suất bằng 0 và không còn lệnh QUEUED/SENDING chưa xử lý. |
| Hồ sơ | Sửa họ tên, email cảnh báo và ô theo dõi. Người dùng không tự sửa role qua API hồ sơ. |
| Thông báo | Chỉ hiện cảnh báo theo ô theo dõi hoặc cảnh báo toàn bãi. Đánh dấu đã đọc được lưu riêng cho từng tài khoản. |
| Quản trị | Người dùng thường không truy cập API admin. Admin tìm tài khoản và đổi vai trò, không thể hạ vai trò quản trị viên cuối cùng. |
| Lịch sử | Lọc theo từ khóa, ngày, ô đỗ; phân trang; biểu đồ nhiệt độ và CSV. Ký tự regex trong từ khóa được tìm theo nghĩa literal. |
| Ảnh P2 | Khi thử sạc lúc đỗ lệch, Python xử lý cảnh báo và ảnh theo pipeline cũ. Admin xem được ảnh gần nhất, ảnh không đi trong luồng telemetry công khai. |
| Đối chiếu lệnh | Admin nhập ghi chú và đối chiếu trạng thái thực tế. REVIEWED có nhật ký và không tự phát lại lệnh. |
| PWA | Có manifest và Service Worker. Thông báo trình duyệt hoạt động khi được cấp quyền và ứng dụng đang mở. |
| Số đo | Không có SOC/điện năng thì bản ghi mới để trống. Lịch sử cũ có nhãn nguồn dữ liệu. Không coi công suất PWM là số đo kW hoặc kWh. |

Có thể chạy toàn bộ kiểm thử tự động trước hoặc sau kiểm tra thủ công.

```bash
yarn test
yarn test:e2e
yarn test:python
yarn check:syntax
yarn check:hub
yarn build
```

Kiểm thử trình duyệt cần Chromium. Dùng `yarn playwright install chromium --only-shell` hoặc biến PLAYWRIGHT_CHROMIUM_EXECUTABLE tới trình duyệt có sẵn.

Để kiểm tra bản production, chạy `yarn build` rồi `yarn start`. Địa chỉ mặc định vẫn là cổng 3001. Các kiểm thử tự động có dùng provider/API giả lập và PostgreSQL cục bộ, vì vậy phần email, MQTT, camera và Supabase trực tuyến cần được đối chiếu với môi trường thật.

Đã có protocol v3 cho ACK và đối soát tự động. Xem [DOI-SOAT-THIET-BI.md](DOI-SOAT-THIET-BI.md) để bật tính năng; bản firmware cũ và cấu hình chưa bật vẫn dùng luồng kiểm tra thủ công.
