# Rà soát sau khi chạy thử web

## Đã xử lý

- Gom schema gốc và migration 001–007 vào `database/INSTALL.sql`, chạy trong một transaction. Kiểm thử chạy lại trên database có tài khoản admin, đặt chỗ và bản ghi lịch sử để kiểm tra không mất dữ liệu hoặc hạ quyền admin.
- Thêm `yarn setup` và `yarn doctor`. Tạo khóa còn thiếu, giữ nguyên `.env` đã có, báo định dạng khóa sai mà không in giá trị bí mật.
- Khi nghiệp vụ database lỗi, bãi đỗ vẫn hiển thị telemetry từ thiết bị qua API trạng thái riêng. Các thao tác đặt chỗ/sạc bị khóa cho tới khi tải được quyền sở hữu và phiên từ database. Có nút thử lại; không biến lỗi tải thành danh sách rỗng như đã tải thành công.
- Đồng bộ gas_pct, state và cable theo telemetry firmware. Phần trăm chargePower được hiển thị là PWM, không gắn đơn vị W.
- Khóa trạng thái trực tuyến khi telemetry cũ; không để request poll chồng nhau hoặc snapshot cũ ghi đè snapshot mới hơn.
- Bỏ mã yêu cầu đã bị từ chối dứt khoát khi người dùng thử lại; giữ nguyên mã khi kết quả chưa xác định để tránh phát lệnh hai lần.
- Phản hồi lưu hồ sơ hoặc đổi mật khẩu đến sau khi đăng xuất không được khôi phục phiên cũ. Lưu hồ sơ không ghi đè access token mới được refresh.
- Lịch sử cá nhân phân biệt phiên đã tải, phiên đang mở, pin mục tiêu và thời lượng phiên; không coi phiên đang mở là đã sạc thực tế. Lỗi tải không hiển thị câu “chưa có phiên”.

## Cần xác minh với môi trường của chủ dự án

Database trực tuyến đang báo thiếu migration bãi đỗ trong ảnh chạy thử. Chưa áp dụng SQL lên database đó trong phiên này. Cần chạy `database/INSTALL.sql` bằng quyền quản trị Supabase. Kết nối trình duyệt của chủ dự án không khả dụng từ phiên làm việc này, nên không thể tự thao tác SQL Editor đang đăng nhập.

Tài khoản trong ảnh chỉ có menu người dùng. Nếu cần admin, cấp role riêng cho tài khoản đã đăng ký theo CAI-DAT.md. Không suy ra quyền admin từ tên đăng nhập.

MQTT đang tắt trong cấu hình người dùng đã cung cấp. “Chờ kết nối” là đúng trạng thái. Cần broker, firmware và telemetry thật để kiểm tra end-to-end. Python Camera/Hub, model AI, email và LAN chưa được xác minh với phần cứng thật.

Đã bổ sung ACK protocol v3 và tự đối soát phiên, cần bật cấu hình và cập nhật firmware. Chưa có đo SOC thực tế, tự ngắt theo SOC, Web Push khi đã đóng web hoặc hiệu chuẩn ROI camera trong React. Một tiến trình Node và một bãi A01–A04 là phạm vi triển khai hiện tại.

## Cập nhật đối soát protocol v3

Các mục ACK, tự đóng phiên và số đo cá nhân đã có phần triển khai qua migration 008 và firmware protocol v3, thay cho giới hạn nêu trong bản rà soát trước. Cần bật đối soát nền, khóa server và nạp đồng bộ firmware; chưa xác minh mạch thật. Xem DOI-SOAT-THIET-BI.md. SOC thực tế, Web Push và hiệu chuẩn ROI trên React vẫn ngoài phần đã hoàn tất.
