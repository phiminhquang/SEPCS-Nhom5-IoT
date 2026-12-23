# ACK và đối soát phiên theo telemetry

## Kích hoạt

1. Cập nhật repo, chạy lại `database/INSTALL.sql` hoặc riêng migration `008_device_reconciliation.sql` nếu đã có 001–007.
2. Nạp bản firmware mới cho cả ESP32 (`firmware/esp32/esp_slave`) và ESP8266 gateway (`firmware/esp8266/esp_master`). Frame SEPCS chuyển sang protocol v3; phải cập nhật cả hai phía. Bản demo ESP32 cũng hỗ trợ v3.
3. Trong `.env` riêng trên máy chủ Node, điền `SUPABASE_SERVICE_ROLE_KEY` và đặt `RECONCILE_ENABLED=true`. Giữ khóa trên server; không commit hoặc gửi xuống React. Bật MQTT và khởi động lại Node.
4. `yarn doctor` báo trạng thái đối soát. Phần nền không hoạt động nếu thiếu khóa hoặc chưa bật, nhưng web và chế độ kiểm tra thủ công vẫn dùng được.

## Ý nghĩa xác nhận

PUBLISHED chỉ có nghĩa broker nhận lệnh. Firmware phát ACK qua topic `/ack` với commandId, commandSeq, deviceBootId và protocolVersion. PROCESSED nghĩa ESP đã đi qua bộ quyết định an toàn và xử lý lệnh; không đồng nghĩa relay đã cấp điện hoặc xe đang sạc. Telemetry mới là nguồn trạng thái đầu ra.

Mỗi lệnh được gắn boot ID và số thứ tự trước khi gửi. ESP không thực hiện lệnh dành cho boot cũ, lệnh trùng hoặc lệnh có số thứ tự đã qua. Cache nhỏ giữ ACK gần nhất; mốc số thứ tự cao nhất vẫn chặn thực thi lại khi cache đã vòng. Sau khi khởi động lại, boot ID mới chặn gói điều khiển của boot trước mà không cần ghi flash cho mỗi lệnh.

Khi ACK thất lạc, Node gửi `ackRequest` để hỏi trạng thái đã biết. ESP không gọi các thao tác đầu ra cho yêu cầu này. ACK không rõ hoặc quá cũ vẫn được hiển thị riêng để quản trị viên đối chiếu. Không phát lại lệnh điều khiển để đoán kết quả.

ESP-NOW gateway chỉ chuyển tiếp ACK của ESP32, không tự xác nhận việc gửi radio là thực thi thành công. Mất gói vẫn có thể xảy ra; truy vấn ACK được thử lại khi có dữ liệu trực tuyến. Nếu không có bằng chứng, hệ thống giữ trạng thái chưa xác nhận.

## Tự đóng phiên

RPC đối soát chỉ cho `service_role`, không cho tài khoản người dùng hoặc anon. Chỉ dùng telemetry live hợp lệ, không dùng retained. Checkpoint boot/sequence lưu trong PostgreSQL để bỏ qua snapshot lặp, đảo thứ tự và boot đã nghỉ kể cả khi Node khởi động lại.

Phiên cần đã từng quan sát thấy xe, rồi có ít nhất ba mẫu mới liên tiếp xác nhận EMPTY, occupied=false, chargePower=0, siêu âm còn tốt và camera không bị che. Khoảng trống phải kéo dài ít nhất 5 giây; mỗi khoảng cách mẫu tối đa 15 giây. Lệnh chưa có ACK hoặc chưa được đối chiếu sẽ chặn tự đóng. Bản tin khởi động đầu tiên không tự giải phóng ô.

Đóng phiên và nhả active_session diễn ra trong cùng transaction, có khóa slot/session. Không phụ thuộc người dùng mở web. Nếu mất dữ liệu, cảm biến lỗi, chưa từng thấy xe hoặc còn lệnh không rõ kết quả, phiên được giữ lại để kiểm tra thủ công. Lệnh của boot cũ được đánh dấu BOOT_CHANGED, không giả định đã thành công trước khi khởi động lại.

## Số đo

Nhiệt độ cao nhất chỉ lấy từ cảm biến còn hợp lệ. Thời gian sạc quan sát chỉ cộng các khoảng liên tiếp cùng boot, không quá 15 giây và cả hai đầu khoảng đều có sạc. Khoảng mất mạng không được tự cộng; có cờ measurement_complete=false để thể hiện gián đoạn.

Điện năng chỉ lấy chênh lệch bộ đếm energy_kwh_total đo thật theo từng ô. Thiếu bộ đếm thì để trống. Counter giảm, đổi boot hoặc gián đoạn khiến tính liên tục không chắc chắn sẽ làm điện năng không đủ dữ liệu. Không lấy phần trăm PWM đổi ra W/kWh. Đây là số đo các khoảng quan sát được, không mặc định là toàn bộ năng lượng từ đầu phiên.

Firmware của sa bàn hiện chưa có đồng hồ điện năng thật; do đó trường kWh có thể vẫn trống. Chức năng nhận counter đã được triển khai và kiểm thử với dữ liệu giả lập, không tạo số đo giả cho thiết bị hiện tại.

## Phạm vi và kiểm chứng

Chạy một tiến trình Node và một bãi A01–A04. Tin cậy broker và tài khoản MQTT của thiết bị; không coi đây là hệ thống đa thiết bị với định danh PKI. Flash đồng bộ v3 trước khi bật đối soát. Thiết bị protocol cũ vẫn được hiển thị và điều khiển theo luồng cũ, nhưng không đủ bằng chứng để đối soát tự động.

Đã kiểm tra SQL/RLS, worker, giao thức C++ thuần và giao diện bằng test tự động. Môi trường làm việc chưa có Arduino CLI/toolchain ESP hoặc phần cứng nối thật, nên chưa biên dịch đầy đủ hai sketch/nạp firmware và chưa xác minh end-to-end trên Supabase/MQTT/ESP thật. Cần kiểm tra kích thước bộ đệm, RAM, luồng gateway và mất kết nối trên bộ mạch thực tế trước khi vận hành.

Khi một lệnh chưa rõ kết quả không thể đối chiếu, người vận hành có thể chủ động gửi lệnh dừng mới, xác nhận telemetry và chờ truy vấn ACK của lệnh cũ. Số thứ tự mới khiến ESP không thực hiện lệnh cũ đến muộn. Không tự gửi dừng hoặc bật lại sạc để suy đoán ý định người dùng.

Header giao thức có bản chuẩn ở firmware/shared và bản đồng bộ cạnh mỗi sketch để Arduino IDE/CLI đóng gói đúng thư mục. Khi sửa header chuẩn, chạy `yarn firmware:sync`. Broker cần cho ESP/gateway publish topic /ack và Node subscribe topic đó, đồng thời giữ quyền publish /control cho Node.
