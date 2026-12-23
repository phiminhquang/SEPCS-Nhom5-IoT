# Khởi chạy SEPCS

`START_SEPCS.bat` trong thư mục gốc và file cùng tên ở thư mục này đều mở ứng dụng React + Express MVC bằng `yarn dev`. Web và API dùng chung cổng 3001. Cần Node.js 22 trở lên.

`START_HARDWARE.bat` mở công cụ Python cũ để quản lý Camera, Hub và nạp firmware. Chạy web Node trước khi dùng nút mở web trong công cụ phần cứng. Python Hub cổng 18891 chỉ phục vụ API ảnh và thiết bị, trang gốc sẽ chuyển sang web Node.

Có thể chạy các phần Python bằng `yarn start:hub` và `yarn start:camera` từ thư mục gốc. Cấu hình chung nằm trong `.env`. Cấu hình `cloud_hub/.env.local` cũ vẫn được đọc dự phòng.

Bản EXE đã đóng gói từ trước không tự cập nhật khi mã Python thay đổi. Dùng các file BAT trong repository để chạy phiên bản mã hiện tại.
