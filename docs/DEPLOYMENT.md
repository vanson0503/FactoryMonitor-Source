# Vận hành FactoryMonitor

## Cài đặt

Chạy trực tiếp các script ở thư mục gốc theo `HUONG_DAN_TRIEN_KHAI.md`. Server yêu cầu Ubuntu 22.04 x86-64, máy trạm yêu cầu Ubuntu 26.04 x86-64. Bộ cài kiểm tra phiên bản trước khi thay đổi hệ thống.

Python 3.12.16 nằm trong `runtimes/`, wheel Python nằm trong `wheels/`, gói Ubuntu nằm trong `apt/`. Bộ cài xác minh SHA256 trước khi sử dụng. Khi thiếu gói hệ điều hành, APT chỉ dùng kho cục bộ tạm thời. Không cần Internet để tải các gói này. Máy cần sẵn hệ điều hành Ubuntu hoạt động với APT, systemd và các công cụ cơ bản như `tar` và `sha256sum`.

Runtime của Server nằm ở `/opt/factorymonitor-server/runtime/python`, của máy trạm ở `/opt/factorymonitor/runtime/python`. Mỗi bên có venv riêng. Không sửa Python hệ thống. Bộ cài không ghi đè bản cài đang tồn tại. Nếu cài dở, kiểm tra dịch vụ, thư mục `/opt` và cơ sở dữ liệu trước khi khôi phục.

File `factorymonitor.conf` được Server điền sau khi cài. Chép file qua kênh tin cậy sang máy trạm. Thay đổi file sau khi cài không đổi địa chỉ hay cổng dịch vụ đã cài. Máy trạm cần kết nối HTTPS đến Server qua LAN.

## Dịch vụ và dữ liệu

- Server dùng `factorymonitor-server` và PostgreSQL. Cấu hình ở `/etc/factorymonitor/server.env`, dữ liệu ở `/var/lib/factorymonitor-server`.
- Máy trạm dùng `factorymonitor-agent`. Dữ liệu và thông tin đăng ký nằm ở `/var/lib/factorymonitor/agent`.
- File nhận từ máy trạm nằm trong `Received/device-<id>` dưới `/var/lib/factorymonitor-server/files`.
- Kiểm tra dịch vụ bằng `systemctl status factorymonitor-server` hoặc `systemctl status factorymonitor-agent`.

Sao lưu PostgreSQL, thư mục dữ liệu và cấu hình Server. Giới hạn cổng Dashboard bằng firewall hoặc VLAN. Dashboard không yêu cầu tài khoản. Nút Cài đặt trên Dashboard cho phép kiểm soát truy cập từ máy trạm. Có thể cấu hình `DASHBOARD_ADMIN_IPS` trong `server.env` và khởi động lại dịch vụ.

## Remote và truyền file

Remote cần phiên desktop đã đăng nhập và mở khóa. X11 dùng bộ thu hình hiện có. GNOME Wayland dùng Mutter D-Bus và PipeWire để chia sẻ màn hình chính và nhận chuột, bàn phím. Phiên GNOME có thể hiển thị chỉ báo chia sẻ. Không có bước xác nhận tại máy trạm. Các desktop Wayland khác và màn hình đăng nhập chưa được hỗ trợ.

Giao diện D-Bus của Mutter là API nội bộ và có thể thay đổi giữa các bản GNOME. Khi Remote báo lỗi, chạy `bash diagnose-linux-remote.sh` trong Terminal của phiên desktop để kiểm tra dịch vụ và các thư viện.

Máy trạm có thể duyệt các đường dẫn mà Agent đọc được để gửi file về Server. Khi gửi từ Server, chọn file trên Server và thư mục đích trên máy trạm. Quyền truy cập file trên Server theo quyền của dịch vụ và các đường dẫn nhạy cảm được bảo vệ.

## Cập nhật Agent

Trên Server, cập nhật mã nguồn trong `/opt/factorymonitor-server/client`, tăng `VERSION` trong `client/version.py`, rồi bấm **Cập nhật phiên bản Client** trên Dashboard. Máy online nhận bản mới ở chu kỳ kiểm tra tiếp theo. Máy offline kiểm tra khi kết nối lại.

Với Ubuntu 26.04 x86-64, Agent tự cài GStreamer, PipeWire plugin và `dbus-next` khi thiếu, cập nhật launcher và khởi động helper cho phiên Wayland đang hoạt động. Kho Ubuntu và wheel được ghim SHA256 trong mã Agent đã ký. Agent chỉ dùng kho APT cục bộ đã xác minh. Nếu cài thất bại, bản cập nhật ở trạng thái **Đang cài** và Agent thử lại sau khoảng một phút.

Khi thay bộ phụ thuộc, cập nhật các SHA256 trong `shared/client_runtime.py`, chuẩn bị lại kho và nâng `VERSION`. Runtime Python nền vẫn được cài cùng bộ cài ban đầu.

## Dừng và gỡ

Chạy `sudo bash uninstall-linux.sh --stop` trong thư mục nguồn để dừng dịch vụ và helper trên máy hiện tại. Dữ liệu được giữ lại. Dịch vụ có thể chạy lại khi khởi động hoặc đăng nhập desktop.

Để gỡ sạch, sao lưu dữ liệu cần giữ rồi chạy `sudo bash uninstall-linux.sh` và nhập `XOA`. Script xóa dữ liệu FactoryMonitor, cấu hình, dịch vụ và trên Server xóa cơ sở dữ liệu cùng vai trò PostgreSQL của ứng dụng. Dùng `--yes` để bỏ bước hỏi. Các gói Ubuntu và PostgreSQL dùng chung được giữ lại. Nếu thiếu `server.env`, script giữ nguyên PostgreSQL để tránh xóa nhầm.

## Bảo mật và bảo trì gói

Token đăng ký và fingerprint nằm trong file cấu hình sau khi cài. Giữ kín token. Server tạo CA và khóa ký bản cập nhật khi cài. Cấu hình, khóa và dữ liệu dịch vụ cần được sao lưu an toàn.

Kho Ubuntu đi kèm là bản chụp các gói đã ký tại thời điểm chuẩn bị. Sau khi triển khai, cập nhật bảo mật hệ điều hành theo quy trình quản trị của đơn vị. Để làm mới bộ gói cho bản nguồn, dùng `scripts/vendor_ubuntu_packages.py` trên máy phát triển có Internet, `gpgv` và keyring Ubuntu phù hợp. Sau khi xác minh, cập nhật SHA256 của `SHA256SUMS` trong `installers/bundled_ubuntu.sh` và `scripts/verify_installers.py`.

Script `scripts/build_installers.py` chỉ dành cho trường hợp cần tạo file Linux tự giải nén. Cài trực tiếp từ thư mục nguồn không cần chạy bước này.
