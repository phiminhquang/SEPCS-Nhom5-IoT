# Giữ giao diện gốc khi chuyển sang React

Giao diện lấy từ `web_app/front_end/index.html`, `styles.css` và phần SVG xe trong `js/charts_nav.js` của bản ZIP đã gửi. Bản CSS gốc được giữ nguyên tại `src/views/original/styles.css`. Các template JSX trong cùng thư mục giữ cấu trúc HTML, tên class và ID của màn hình cũ. Component `Bound` chỉ thay dữ liệu, sự kiện hoặc vùng con theo ID bằng React.

Các trang Giới thiệu, Bãi đỗ, Cảm biến, Điều khiển, An toàn, Lịch sử và Mô phỏng dùng lại cấu trúc gốc. Thanh trên, menu di động, chế độ sáng/tối và hộp đăng nhập dùng lại kiểu dáng gốc. Các chức năng quản trị bổ sung vẫn truy cập được ở cuối trang.

Dữ liệu hiển thị lấy từ API Node và Socket.IO. Khi chưa có thiết bị, chỉ số để trống hoặc hiện chờ kết nối. Nút chọn mức pin ghi nhận mục tiêu phiên, không giả lập SOC thực tế. Lịch sử cá nhân chỉ hiển thị các trường có dữ liệu của chính tài khoản đang đăng nhập.

Các cấu hình MQTT, Supabase và token Camera nằm trong `.env` máy chủ. Các biểu mẫu kết nối trực tiếp từ trình duyệt của bản cũ được thay bằng trạng thái thực tế qua API. Đăng nhập/đăng ký vẫn dùng email và JWT của bản MVC, với các trường họ tên và xác nhận mật khẩu đã bổ sung.

Mô phỏng chỉ thay trạng thái trong trang mô phỏng, không phát MQTT, thay trạng thái thật hoặc ghi dữ liệu giả vào database. Các nút điều khiển thật ở trang Điều khiển gọi API có xác thực admin và Joi, dùng đúng các trường `gate`, `fanLevel`, `buzzer`, `action`, `slotId` và `pillarState` mà firmware hiện có xử lý.

Kiểm tra gồm build React, kiểm thử backend và trình duyệt, chế độ sáng/tối, menu di động và chọn ô đỗ trên màn hình nhỏ. Chưa kiểm chứng phần cứng và database Supabase trực tuyến trong môi trường này.
