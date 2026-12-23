# Cài đặt và kiểm tra SEPCS

Dùng Node.js 22 trở lên và Yarn 1.22.22. Thao tác trong thư mục có `package.json` của repo đã clone. Nếu repo nằm trong `Car-main/Car`, cần vào thư mục con `Car` trước.

```powershell
git pull origin main
yarn install --frozen-lockfile
yarn setup
yarn doctor
```

`yarn setup` tạo `.env` nếu chưa có, bổ sung các khóa JWT còn trống và tạo `database/INSTALL.sql`. Khóa đã có và cấu hình kết nối được giữ nguyên. Không in khóa ra terminal. `.env` không được commit. Nếu một khóa hiện có sai định dạng, `yarn doctor` báo lỗi; chạy `yarn auth:keys` rồi chép giá trị mới vào `.env` nếu cần thay khóa. Thay khóa sẽ làm các phiên cũ không còn hợp lệ.

## Cài database trong một lần

Dùng quyền quản trị dự án Supabase, mở SQL Editor và chạy **toàn bộ** `database/INSTALL.sql`. File gồm schema gốc, bảng hồ sơ và migration 001 đến 008, trong một transaction. Có thể chạy lại; dữ liệu hiện có và vai trò tài khoản không bị đặt lại. Kiểm thử tự động kiểm tra tính chất này trên PostgreSQL cục bộ. Chưa xác minh trên database trực tuyến của bạn.

Trên PowerShell có thể sao chép file vào clipboard:

```powershell
Get-Content .\database\INSTALL.sql -Raw | Set-Clipboard
```

Không dán chỉ migration 006 rồi bỏ qua các migration khác. File 006 chỉ phục vụ phiên JWT, còn bãi đỗ cần migration 001. Để tạo lại file tổng hợp sau khi sửa các file SQL nguồn, chạy `yarn db:bundle`.

Nếu SQL Editor báo lỗi, transaction sẽ không áp dụng dở bộ cài. Giữ nguyên lỗi để đối chiếu; không xóa bảng hoặc dữ liệu để thử lại.

## Tài khoản admin đầu tiên

Đăng ký tài khoản qua web. Sau đó chạy câu sau bằng SQL Editor với email đã đăng ký:

```sql
UPDATE public.user_profiles
SET role = 'admin'
WHERE lower(email) = lower('THAY_BANG_EMAIL_DA_DANG_KY')
RETURNING id, email, role;
```

Phải có một dòng kết quả `role = admin`. Đăng xuất và đăng nhập lại. Đặt tên đăng nhập là `admin` không tự cấp quyền quản trị. Tài khoản chỉ dùng tên đăng nhập được ánh xạ theo quy ước của dự án; khi cấp quyền hãy dùng đúng email nội bộ đang có trong bảng hồ sơ, tránh nhầm với một tài khoản Gmail khác.

## Chạy web và phần cứng

```powershell
yarn dev
```

Mở đúng địa chỉ `CLIENT_ORIGIN` trong `.env`, mặc định http://127.0.0.1:3001. `localhost` và `127.0.0.1` có cookie riêng và phải khớp origin backend cho phép. Production dùng `yarn build` rồi `yarn start`.

`MQTT_ENABLED=false` là chế độ web chưa kết nối thiết bị. Dòng “Chờ kết nối” là trạng thái thật, không phải lỗi giao diện. Muốn điều khiển ESP, điền cấu hình MQTT, bật MQTT_ENABLED và kiểm tra firmware gửi telemetry mới. Khi dữ liệu cũ hơn 15 giây, các thao tác cần thiết bị sẽ bị khóa.

Camera, email cảnh báo và trao đổi LAN vẫn do Python đảm nhiệm:

```powershell
yarn start:hub
yarn start:camera
```

Cần model AI, cấu hình camera và thiết bị thật để xác minh phần này. `yarn doctor` chỉ kiểm tra cấu hình cục bộ, không xác nhận migration đã được chạy hoặc thiết bị đã kết nối.

## Giới hạn hiện tại

Chỉ hỗ trợ một bãi A01–A04 và một tiến trình Node gửi lệnh. PUBLISHED là broker đã nhận lệnh; ACK protocol v3 xác nhận ESP đã xử lý commandId, còn kết quả đầu ra phải đối chiếu telemetry. Không coi phần trăm PWM là công suất W hoặc điện năng kWh. Mục tiêu pin chỉ lưu hồ sơ, chưa tự ngắt theo SOC thực tế. Push khi đã đóng web và hiệu chuẩn ROI trực tiếp trong React chưa được triển khai.

Đã có protocol v3 cho ACK và đối soát tự động. Xem [DOI-SOAT-THIET-BI.md](DOI-SOAT-THIET-BI.md) để bật tính năng; bản firmware cũ và cấu hình chưa bật vẫn dùng luồng kiểm tra thủ công.
