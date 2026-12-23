# Xác thực JWT do Node.js phát hành

Node.js tự ký access JWT và refresh JWT bằng thư viện jsonwebtoken. Supabase Auth tiếp tục quản lý tài khoản, mật khẩu, xác nhận email và khôi phục mật khẩu. Các API của ứng dụng sử dụng JWT do Node ký.

| Thành phần | Vai trò |
| --- | --- |
| src/services/tokenService.js | Ký và kiểm tra JWT, mã hóa thông tin kết nối Supabase |
| src/services/authService.js | Cấp phiên, xoay refresh token, thu hồi phiên |
| src/models/jwtSessionModel.js | Lưu trạng thái phiên trong Supabase |
| src/middlewares/auth.js | Xác thực access JWT và kiểm tra phiên còn hiệu lực |
| src/services/authCookieService.js | Đặt và xóa cookie HttpOnly |
| src/middlewares/authOrigin.js | Kiểm tra nguồn gọi API xác thực |
| src/views/services/api.js | Gửi Bearer token, refresh và khôi phục phiên |

## Cấu hình

Chạy `yarn auth:keys` một lần và chép ba giá trị vào file `.env` riêng của bạn. Lệnh này in khóa mới và không tự ghi hoặc thay thế cấu hình. Không commit các giá trị vừa tạo. Giữ nguyên khóa khi khởi động lại ứng dụng để phiên đang dùng tiếp tục hợp lệ.

```env
JWT_SECRET=<khóa ký access token>
JWT_REFRESH_SECRET=<khóa ký refresh token khác access key>
AUTH_ENCRYPTION_KEY=<khóa AES-256 dạng base64>
JWT_ISSUER=sepcs
JWT_ACCESS_TTL=900
JWT_REFRESH_TTL=604800
AUTH_COOKIE_SAMESITE=lax
```

Hai khóa ký cần tối thiểu 32 ký tự và khác nhau. Khóa mã hóa là 32 byte được biểu diễn bằng base64. Khi triển khai HTTPS, đặt CLIENT_ORIGIN đúng tên miền. Cookie Secure tự bật theo HTTPS của CLIENT_ORIGIN hoặc có thể cấu hình AUTH_COOKIE_SECURE=true. Nếu frontend nằm ở site khác, SameSite=None cần HTTPS và cookie Secure. Bản mặc định chạy web và API cùng origin.

Chạy `database/migrations/006_node_jwt_sessions.sql` và `007_private_history_reads.sql` sau các migration trước. Bảng sepcs_jwt_sessions chỉ lưu metadata phiên và hash refresh JWT. Các row được giới hạn theo người dùng bằng RLS. Mã hóa thông tin kết nối Supabase giúp backend tiếp tục dùng quyền truy cập dữ liệu của từng người, không cần dùng service-role key để bỏ qua RLS.

## Luồng phiên

Đăng nhập hoặc đăng ký có phiên hợp lệ sẽ tạo một session ID trong database. Node trả access JWT và thông tin người dùng qua JSON. Refresh JWT được đặt trong cookie HttpOnly ở đường dẫn /api/auth, có SameSite và thời hạn. JSON của luồng này không chứa refresh token.

Access JWT mặc định có hiệu lực tối đa 15 phút và được giới hạn thêm bởi thời hạn access token của Supabase. Refresh JWT và phiên mặc định có thời hạn tuyệt đối 7 ngày. Refresh không kéo dài ngày hết hạn tuyệt đối của phiên.

Payload có sub, sid, jti, type, iat, exp, issuer và audience. Thư viện kiểm tra chữ ký HS256, issuer, audience, loại token và thời hạn trước khi giải mã phần thông tin provider. Thông tin kết nối Supabase được mã hóa bằng AES-256-GCM, gắn với người dùng, phiên và loại token. Mật khẩu không nằm trong JWT.

Mỗi request riêng tư còn kiểm tra session chưa bị thu hồi hoặc hết hạn trong database. Backend sau đó dùng thông tin provider đã giải mã để truy vấn Supabase theo đúng RLS. Quyền admin tiếp tục được đọc từ bảng hồ sơ, tránh phụ thuộc vào role có thể đã thay đổi sau lúc cấp token.

Refresh JWT được xoay vòng bằng thao tác compare-and-swap trong PostgreSQL. Những request lặp đồng thời trên cùng tiến trình Node có cửa sổ retry 2 giây để nhận cùng kết quả. Một refresh hash cũ đi tới bước xoay phiên sau cửa sổ này sẽ thu hồi phiên. Supabase cũng có quy tắc từ chối refresh token của provider. Thiết kế hiện dành cho một tiến trình Node quản lý phiên. Nếu triển khai nhiều instance, cần chia sẻ khóa refresh và bộ nhớ retry giữa các instance.

React giữ access token trong RAM. Khi tải lại trang, ứng dụng dùng cookie để xin access JWT mới và đọc lại hồ sơ. Route riêng tư đợi khôi phục phiên trước khi chuyển tới đăng nhập. Lỗi kết nối tạm thời hiển thị nút thử lại. Nhiều request hết hạn dùng chung một lần refresh.

Đăng xuất thu hồi session trong database, xóa cookie và xóa phiên ở React. JWT còn thời hạn cũng bị từ chối khi session đã bị thu hồi. Trang hồ sơ cho phép xem và thu hồi các phiên của chính mình.

## API

| Method | Path | Dữ liệu |
| --- | --- | --- |
| POST | /api/auth/signup | email, password, confirm_password, full_name |
| POST | /api/auth/login | email, password |
| POST | /api/auth/refresh | JSON rỗng, refresh JWT trong cookie |
| POST | /api/auth/logout | Bearer access JWT, JSON rỗng |
| GET | /api/auth/me | Bearer access JWT |
| GET | /api/auth/sessions | Các phiên còn hiệu lực của chính mình |
| POST | /api/auth/revoke-session | sessionId, Bearer access JWT |
| POST | /api/auth/password | password, confirm_password, Bearer access JWT và cookie |
| POST | /api/auth/forgot-password | email |
| POST | /api/auth/callback | Thông tin xác minh từ email Supabase |

Request thông thường có Authorization Bearer và credentials include. Backend giữ Cache-Control no-store cho API. Request xác thực từ Origin khác CLIENT_ORIGIN bị từ chối trước khi xử lý cookie.

Luồng email Supabase có thể đưa access/refresh của provider vào fragment của URL hoặc token_hash theo template email. Trang callback nhận thông tin đó một lần, xóa URL và đổi sang phiên JWT của Node. Các API ứng dụng và truy vấn dữ liệu tiếp theo sử dụng JWT của Node.

## Kiểm thử và giới hạn môi trường

Kiểm thử có ký JWT thật bằng jsonwebtoken, sửa token, sai issuer/audience, dùng nhầm loại token, hết hạn, refresh đồng thời, replay, đăng xuất, RLS của bảng phiên, cookie HttpOnly và khôi phục sau khi reload. Provider được giả lập trong những kiểm thử không có kết nối Supabase thật. Chưa áp dụng migration lên database trực tuyến hoặc xác minh email/provider trong môi trường thật.

Tài liệu tham khảo gồm [jsonwebtoken](https://github.com/auth0/node-jsonwebtoken), [Supabase Auth](https://supabase.com/docs/guides/auth/sessions) và [thuộc tính cookie](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie).

Migration 007 đưa quyền đọc trực tiếp các bảng lịch sử về admin, đồng nhất với API. Dashboard hiện tại vẫn đọc trạng thái công khai từ Node/MQTT. Các quyền ghi phục vụ Hub và thiết bị từ phiên bản cũ được giữ để duy trì tích hợp hiện có.

## Phản hồi trên giao diện

Đăng ký và đăng nhập hiển thị thông báo Notyf. Form đăng ký dùng chung schema Joi với backend, báo đang xử lý và chặn gửi trùng. Kết quả cần xác nhận email được hiển thị ngay trong form. Nếu backend cấp phiên trực tiếp, thông báo thành công vẫn hiện sau khi chuyển trang. Lỗi API, mất kết nối hoặc chờ quá 20 giây được thông báo; form giữ dữ liệu để sửa hoặc thử lại.

## Tên đăng nhập không cần dấu @

Đăng ký và đăng nhập nhận email thật hoặc tên 3–32 ký tự không dấu, gồm chữ, số, dấu chấm, gạch dưới và gạch ngang. Tên được chuẩn hóa chữ thường và ánh xạ nội bộ theo quy ước `ten@sepcs.vn` của bản gốc để tương thích tài khoản cũ. Namespace này dành cho tài khoản tên đăng nhập, không dùng làm email nhận thư.

Đăng ký bằng tên đăng nhập kiểm tra Supabase cho phép tạo tài khoản không cần xác nhận email trước khi tạo người dùng. Nếu chưa cho phép, API báo lỗi và người dùng có thể dùng email thật. Tài khoản chỉ có tên đăng nhập không dùng luồng khôi phục bằng email; cần quản trị viên xử lý đặt lại mật khẩu. Các trường email nhận cảnh báo vẫn kiểm tra định dạng email.

## Đăng ký lại sau lỗi mở phiên

Supabase có thể tạo tài khoản thành công trước khi Node ghi được phiên JWT. Nếu đăng ký lại trả mã tài khoản đã tồn tại, Node thử xác thực chính mật khẩu vừa nhập qua Supabase rồi mới cấp phiên; không đổi mật khẩu hoặc ghi đè hồ sơ cũ. Sai mật khẩu không được cấp cookie hoặc JWT. Nếu lưu phiên thất bại, API trả SESSION_SETUP_FAILED kèm hướng dẫn lỗi thay vì nói không tạo được tài khoản.

Các lỗi provider được ánh xạ thành thông báo theo nhóm: EMAIL_NOT_CONFIRMED, EMAIL_RATE_LIMIT, WEAK_PASSWORD, SIGNUP_DISABLED, AUTH_DATABASE_ERROR và AUTH_PROVIDER_CONFIG. Không trả nguyên văn lỗi provider có thể chứa thông tin kết nối. Kiểm thử tự động dùng provider giả lập, cần xác minh thêm trên database thật khi có quyền truy cập phù hợp.
