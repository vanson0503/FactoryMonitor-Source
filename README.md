# FactoryMonitor LAN

FactoryMonitor giám sát máy trạm, truyền file, cập nhật Agent và điều khiển desktop trong mạng LAN.

## Cài đặt

Chép nguyên thư mục dự án hoặc dùng thư mục `FactoryMonitor-Source` đã chuẩn bị để triển khai.

- Server Ubuntu 22.04 x86-64 chạy `sudo bash install-linux-server.sh`.
- Chép `factorymonitor.conf` đã được Server điền sang máy trạm Ubuntu 26.04 x86-64, rồi chạy `sudo bash install-linux-client.sh`.
- Mở `https://IP_SERVER:8888` để xem Dashboard. Cổng sửa được trong `factorymonitor.conf` trước khi cài Server.

Python 3.12, wheel và gói Ubuntu nằm trong thư mục nguồn. Bộ cài dùng kho cục bộ, giữ nguyên Python hệ thống. Xem [hướng dẫn triển khai](HUONG_DAN_TRIEN_KHAI.md) và [vận hành](docs/DEPLOYMENT.md).

Remote hỗ trợ X11 và GNOME Wayland trong phiên đã đăng nhập, mở khóa. GNOME Wayland chia sẻ màn hình chính. Giới hạn truy cập Dashboard bằng firewall hoặc VLAN vì Dashboard không yêu cầu đăng nhập.

Phiên bản đầu là 1.0.0. Khi cập nhật qua Dashboard, Agent tự cài phụ thuộc Remote từ kho Server đã xác minh.

Dùng `sudo bash uninstall-linux.sh --stop` để dừng FactoryMonitor trên máy hiện tại.
Dùng `sudo bash uninstall-linux.sh` để gỡ chương trình và dữ liệu sau khi xác nhận.

## Kiểm thử mã nguồn

Trên máy phát triển đã cài các thư viện trong `requirements/dev.txt`, chạy `python -m pytest -q`. Bộ cài trên máy đích không cần môi trường phát triển.
