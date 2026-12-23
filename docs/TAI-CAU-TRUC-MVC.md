# Tái cấu trúc SEPCS

Web được gom thành một dự án Express MVC có React ở `src/views`. Chỉ còn một `package.json`, một `.env` và một `node_modules` tại thư mục gốc. Các thư mục client, server và web_app cũ đã được bỏ khỏi nhánh hiện tại, mã cũ vẫn có trong lịch sử Git.

## Cài đặt và cấu hình

Yêu cầu Node.js 22 trở lên. Chạy `yarn install --frozen-lockfile` rồi `yarn dev`. Mở http://127.0.0.1:3001. Node chạy Express và gắn Vite middleware trong cùng tiến trình để phục vụ React. Nodemon theo dõi backend, Vite cập nhật giao diện khi sửa View.

Chép `.env.example` thành `.env`, điền `SUPABASE_URL` và `SUPABASE_KEY`. Node và Python Hub cũng đọc `cloud_hub/.env.local` làm dự phòng nếu file riêng đó tồn tại. Biến môi trường hệ thống được ưu tiên, tiếp theo là giá trị khác rỗng trong `.env`, rồi cấu hình Hub cũ. Ô cấu hình trống trong file mẫu sẽ dùng giá trị cũ nếu có. Không đặt key đặc quyền trong biến `VITE_`. Các API người dùng sử dụng JWT riêng do Node ký. Backend duy trì thông tin provider đã mã hóa để áp dụng RLS của Supabase theo người dùng. Bản này không cần service-role key cho nghiệp vụ bãi đỗ.

`src/routes` định tuyến request qua middleware đến controller. Controller gọi service cho nghiệp vụ hoặc model cho dữ liệu. Các truy vấn Supabase nằm trong `src/models`. React View gọi API cùng origin qua `src/views/services/api.js`. `server.js` là điểm khởi chạy, `src/app.js` cấu hình Express.

## Cài dữ liệu bãi đỗ trên Supabase

Nếu dùng database gốc đã hoạt động, giữ nguyên các bảng hiện có. Nếu khởi tạo dự án Supabase mới, chạy `cloud_hub/supabase_schema.sql` rồi `cloud_hub/supabase_auth_roles.sql` để tạo bảng lịch sử và hồ sơ. Sau đó mở Supabase SQL Editor bằng tài khoản có quyền sửa schema và chạy lần lượt `database/migrations/001_parking.sql`, `002_history_and_review.sql`, `003_user_alerts.sql`, `004_admin_users.sql`, `005_measured_sessions.sql`, `006_node_jwt_sessions.sql`, `007_private_history_reads.sql`.

Migration 001 thêm bốn bảng `sepcs_parking_slots`, `sepcs_parking_sessions`, `sepcs_device_commands`, `sepcs_parking_requests`. Có thể chạy lại migration này. Các bảng telemetry và phiên sạc cũ không bị sửa. RLS giới hạn người dùng đọc phiên, lệnh và mã yêu cầu của chính mình. Bảng slot không được ghi trực tiếp từ client. Các function kiểm tra `auth.uid()`, dùng khóa transaction để xử lý tranh chấp và cùng mã yêu cầu chỉ tạo một kết quả.

Migration đã được kiểm thử trên PostgreSQL chạy cục bộ qua PGlite, gồm chạy lại migration, quyền sở hữu, RLS, đặt chỗ trùng, yêu cầu lặp, hết hạn giữ chỗ và claim lệnh một lần. Chưa được áp dụng vào Supabase thật vì môi trường hiện không có kết nối quản trị SQL. Khi thiếu migration, API bãi đỗ trả 503 và thông báo cụ thể.

## Tính năng mới

Người dùng đăng nhập có thể đặt chỗ trong 5 phút, hủy đặt chỗ, mở phiên và yêu cầu sạc, gửi yêu cầu dừng, kết thúc phiên sau khi xe rời ô, xem phiên và lệnh của mình, sửa họ tên và tùy chọn email. Mỗi người chỉ giữ một phiên đang mở hoặc một đặt chỗ còn hạn. Profile không nhận trường role để người dùng tự nâng quyền.

Admin có lịch sử cảm biến, biểu đồ nhiệt độ theo từng ô, lịch sử phiên sạc cũ, cảnh báo, trạng thái Camera Python và điều khiển thiết bị. API admin xác minh role từ bảng hồ sơ. Các nút quản trị cũng được ẩn và route được chặn trong React.

Thông tin phiên mới chỉ ghi nhận yêu cầu sử dụng ô đỗ. `requested_at` là thời điểm người dùng gửi yêu cầu. Thông tin này được lưu riêng với `charging_sessions` cũ để tránh ghi đè hoặc ghi trùng khi Python Hub vẫn hoạt động. Mức pin mục tiêu được lưu trong hồ sơ. Phần cứng hiện chưa đo SOC nên chức năng tự ngắt theo phần trăm pin chưa được triển khai. Trạng thái thực tế và công suất sạc được lấy từ telemetry.

## API

| Method | Path | Quyền | Công dụng |
| --- | --- | --- | --- |
| GET | /api/health | Công khai | Cấu hình và trạng thái kết nối |
| GET | /api/state | Công khai | Telemetry gần nhất và độ mới |
| POST | /api/auth/login | Công khai, có giới hạn tần suất | Đăng nhập và cấp JWT Node |
| POST | /api/auth/refresh | Công khai, có giới hạn tần suất | Làm mới token |
| POST | /api/auth/signup, /api/auth/forgot-password, /api/auth/callback | Công khai, có giới hạn tần suất | Đăng ký, khôi phục và xác minh phiên |
| POST | /api/auth/password, /api/auth/logout | Đăng nhập | Đổi mật khẩu, thu hồi phiên |
| GET, POST | /api/alerts, /api/alerts/read | Đăng nhập | Thông báo cá nhân |
| GET | /api/telemetry/export, /api/sessions/export, /api/safety/export | Admin | CSV theo bộ lọc |
| GET, POST | /api/commands, /api/commands/review | Admin | Đối chiếu lệnh có nhật ký |
| GET, POST | /api/users, /api/users/role | Admin | Tài khoản và phân quyền |
| GET | /api/auth/me | Đăng nhập | Danh tính từ phiên JWT Node |
| GET, PATCH | /api/profile | Đăng nhập | Đọc và sửa hồ sơ của mình |
| GET | /api/parking/bootstrap | Đăng nhập | Slot, phiên và lệnh cá nhân |
| POST | /api/parking/reserve | Đăng nhập | Giữ chỗ 5 phút |
| POST | /api/parking/cancel-reservation | Chủ đặt chỗ | Hủy giữ chỗ |
| POST | /api/parking/start-session | Đăng nhập | Mở phiên và yêu cầu sạc |
| POST | /api/parking/stop-charge | Chủ phiên | Yêu cầu dừng sạc |
| POST | /api/parking/finish-session | Chủ phiên | Đóng phiên sau khi xe rời ô |
| GET | /api/telemetry, /api/sessions, /api/safety | Admin | Lịch sử hệ thống cũ |
| POST | /api/control | Admin | Điều khiển phần cứng |
| GET | /api/camera/health, /api/camera/slots | Admin | Trạng thái Python Hub |

Các request thay đổi bãi đỗ nhận `slotId`, `requestId` UUID và `targetSoc` số nguyên từ 1 đến 100, mặc định 80. Dùng lại cùng `requestId` khi chưa rõ kết quả. Cùng mã nhưng khác nội dung trả 409. Backend giữ kết quả yêu cầu trong database. Trình duyệt giữ mã yêu cầu trong sessionStorage, còn access JWT giữ ở RAM, refresh JWT ở cookie HttpOnly và tải lại trang tự khôi phục phiên. Các yêu cầu hết hạn đồng thời dùng chung một lần refresh.

## MQTT và lệnh thiết bị

Mặc định `MQTT_ENABLED=false`. Điền thông tin MQTT từ cấu hình gốc và bật biến này để dùng thiết bị thật. Cũng hỗ trợ các tên cũ `EMQX_HOST`, `EMQX_PORT`, `EMQX_USER`, `EMQX_PASS`, `SEPCS_TOPIC_PREFIX`. TLS được giữ nguyên.

Node subscribe status và lwt. Không có dữ liệu, dữ liệu quá 15 giây, thiếu một trong bốn ô hoặc bản tin retained sẽ không được dùng để duyệt điều khiển. Bắt đầu sạc đối chiếu trạng thái an toàn, nhiệt độ và xác nhận có xe từ firmware. Khi camera trực tuyến, xe cần đúng vạch và súng đã kết nối. Khi camera mất kết nối, API giữ chế độ cảm biến độc lập của firmware với xác nhận có xe sau thời gian chờ tại thiết bị. Camera bị che chặn yêu cầu sạc mới, còn xe đã sạc giữ theo quyết định cục bộ. Lỗi nhiệt độ của ô khác không khóa yêu cầu tại ô còn khỏe. Khi camera xác nhận xe, lỗi cảm biến siêu âm không làm mất chế độ camera độc lập.

Lệnh bãi đỗ được ghi vào database trước, sau đó claim sang SENDING rồi gửi MQTT. PUBLISHED thể hiện broker xác nhận nhận bản tin. Firmware protocol v3 có ACK theo commandId và commandSeq; PROCESSED xác nhận đã xử lý, còn trạng thái sạc lấy riêng từ telemetry. Nếu MQTT hoặc ghi nhận kết quả gặp lỗi, lệnh có thể ở UNKNOWN hoặc SENDING. Gửi lại cùng mã yêu cầu sẽ đọc trạng thái bền vững và không tự phát lệnh lần nữa. Lệnh QUEUED/SENDING còn tồn tại sẽ chặn việc kết thúc phiên. Trong trường hợp tiến trình dừng giữa các bước, admin cần mở trang Đối chiếu lệnh, kiểm tra trạng thái thiết bị và ghi chú xử lý. Admin có thể mở trang Đối chiếu lệnh, kiểm tra thiết bị đang trực tuyến và khớp yêu cầu, nhập ghi chú rồi chuyển lệnh sang REVIEWED. Thao tác được ghi lại và không phát lại lệnh. Trạng thái REVIEWED chỉ xác nhận đối chiếu thủ công, không thể suy ra ACK tương ứng commandId.

Chạy một tiến trình backend chịu trách nhiệm gửi lệnh cho bãi lot1. Khóa trong Node tuần tự hóa thao tác của một ô ở tiến trình đó, còn khóa PostgreSQL và index bảo vệ quyền giữ ô. Chưa hỗ trợ điều phối nhiều backend gửi lệnh, nhiều bãi. Protocol v3 chặn gửi lặp bằng boot ID và số thứ tự tăng. MQTT QoS 1 có thể chuyển lại bản tin, nên không coi cơ chế chống lặp ở ứng dụng là bảo đảm exactly-once ở phần cứng.

## Python và phần cứng

Tiếp tục chạy Camera và Hub theo hướng dẫn cũ. Camera trao đổi trực tiếp với ESP32 qua UDP. Ảnh và email tiếp tục qua Hub, Node chỉ chuyển tiếp các API đọc trạng thái. Không đổi URL nhận ảnh trong Camera sang Node. Chép model từ gói gốc vào `camera_vision/models`. Cấu hình riêng và mật khẩu không nằm trong Git.

## Chạy production

Chạy `yarn install --frozen-lockfile`, `yarn build`, `yarn start` ở thư mục gốc. Express phục vụ React đã build trong `dist/`, API và Socket.IO trên cùng cổng 3001. Đặt CLIENT_ORIGIN tương ứng tên miền thật và dùng reverse proxy HTTPS. Đây là cách chạy đầy đủ ứng dụng trên VPS hoặc dịch vụ hỗ trợ Node chạy liên tục.

Cấu hình Vercel tại thư mục gốc hiện build React từ `src/views` ra `dist`. Vercel cấu hình này chỉ host phần giao diện tĩnh. Nếu chọn Vercel, cần đặt VITE_API_URL tới backend Node đang chạy. Để chạy toàn bộ web trong một ứng dụng, dùng `yarn start` trên máy chủ Node như hướng dẫn trên. Python Camera vẫn cần quyền truy cập camera và LAN của ESP32.

`START_SEPCS.bat` mặc định chạy web Node. `launcher/START_HARDWARE.bat` dành cho công cụ Python phần cứng. Python Hub không phục vụ HTML cũ, trang gốc chuyển sang web Node. Hub và Camera vẫn giữ các API ảnh và UDP hiện có.

## Kiểm tra

`yarn test` chạy kiểm thử API, nghiệp vụ và PostgreSQL/RLS qua PGlite. `yarn build` build React. `yarn check:syntax` kiểm tra cú pháp backend Node. `yarn check:hub` kiểm tra cú pháp Hub và launcher Python. `yarn test:python` kiểm tra Hub giữ API camera và chuyển trang gốc sang Node. `yarn playwright install chromium --only-shell` rồi `yarn test:e2e` chạy Chromium với API giả lập để kiểm tra luồng người dùng. Có thể đặt PLAYWRIGHT_CHROMIUM_EXECUTABLE tới Chromium đã cài.

Kiểm thử trình duyệt không thay thế kiểm thử với Supabase, Camera và MQTT thật. CI đã được cấu hình chạy các bước trên khi push hoặc pull request.

## Chức năng bổ sung

Đăng ký và khôi phục mật khẩu dùng Supabase Auth. Thêm `CLIENT_ORIGIN/auth/callback` vào Redirect URLs trong Supabase. CLIENT_ORIGIN cũng cần khớp Site URL khi chạy thật. Callback nhận session từ link hoặc token_hash, xác minh lại qua Supabase, xóa thông tin nhạy cảm trên URL và chuyển tới màn hình phù hợp. Mật khẩu nhập lại và các dữ liệu request được kiểm tra bằng Joi.

Migration 002 thêm tìm kiếm lịch sử bằng regex, phân trang và đối chiếu lệnh. Model chỉ chọn tên bảng/cột trong danh sách cố định, escape từ khóa và truyền giá trị qua tham số SQL. Có giới hạn độ dài, khoảng ngày và số dòng. CSV có tối đa 1.000 dòng theo bộ lọc, xử lý dấu nháy và ký tự đầu ô có thể bị bảng tính hiểu là công thức.

Migration 003 cung cấp cảnh báo theo watched_slot và trạng thái đã đọc riêng cho từng người. Service Worker hỗ trợ mở trang thông báo và thông báo hệ thống khi web đang chạy. Không có cơ chế push khi đã đóng ứng dụng. Email và ảnh vẫn do Python xử lý để giữ pipeline hiện có và tránh gửi trùng.

Migration 004 thêm tìm kiếm tài khoản và đổi vai trò có audit. Chỉ admin được dùng. Không được hạ vai trò quản trị viên cuối cùng. API hồ sơ cá nhân không nhận trường role.

Node nhận ảnh từ chối qua topic alert_photo vào bộ nhớ, tối đa một bản gần nhất cho mỗi ô. API ảnh yêu cầu admin. Ảnh không được đưa vào luồng Socket.IO công khai. Khi người dùng thử sạc lúc đỗ lệch, Node yêu cầu Python xử lý cảnh báo P2, ảnh và email theo pipeline gốc. Khả năng chụp vẫn phụ thuộc Camera và Python Hub thật.

Sơ đồ bãi trong React minh họa bốn ô và trạng thái thật từ telemetry. Cần dùng giao diện Python để hiệu chuẩn ROI camera, sơ đồ web không cập nhật tọa độ vật lý.

## Xác minh còn cần môi trường thật

Mã web và migration đã được kiểm thử tự động. Chưa thể áp dụng các migration lên Supabase trực tuyến, kiểm tra email gửi thật, bắt tay camera/UDP hoặc thử lệnh phần cứng vì môi trường chưa có quyền quản trị database và thiết bị. Không tạo số liệu SOC hay điện năng giả. Cần cảm biến/thiết bị phù hợp để đo SOC và tự ngắt theo SOC; ACK protocol v3 cần nạp lên cả slave và gateway để kiểm tra với mạch thật.

Migration 005 cho phép để trống các số đo còn thiếu trong lịch sử sạc. Hub mới không tự gán SOC hoặc quy đổi phần trăm PWM thành kWh. Chỉ tính chênh lệch điện năng khi thiết bị cung cấp cả hai số đo bộ đếm energy_kwh_total hợp lệ. Bản ghi cũ giữ nguyên và có nhãn legacy vì có thể chứa số ước tính từ phiên bản trước.

Luồng xác thực hiện dùng JWT do Node phát hành, lưu trạng thái phiên qua migration 006. Xem XAC-THUC-JWT.md để cấu hình khóa và API cookie.
