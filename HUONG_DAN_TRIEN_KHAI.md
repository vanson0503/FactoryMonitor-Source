# Triển khai FactoryMonitor 1.0.0

Chép nguyên thư mục `FactoryMonitor-Source` sang Server và từng máy trạm.
Máy đích dùng Ubuntu x86-64, systemd và kết nối LAN.

## Server Ubuntu 22.04

Trong thư mục nguồn, chạy

```bash
sudo bash install-linux-server.sh
```

`factorymonitor.conf` ở thư mục gốc có `PORT=8888`. Có thể sửa cổng trước khi cài.
Để trống `SERVER_HOST` để tự nhận IP LAN hoặc điền IP/DNS cố định.
Sau khi cài, Server điền địa chỉ, fingerprint và token vào file này.
Giữ kín file vì có token.

## Máy trạm Ubuntu 26.04

Chép `factorymonitor.conf` đã được Server điền vào thư mục nguồn trên máy trạm.
Chạy

```bash
sudo bash install-linux-client.sh
```

Khi thấy **Nhập tên máy trạm**, nhập tên như `LINE1-PC-01` rồi nhấn Enter.
Tên gồm 1–63 chữ ASCII, số, dấu `-` hoặc `_`, bắt đầu bằng chữ hoặc số.
Nhấn Enter để dùng tên gợi ý. Mỗi máy cần một tên riêng.

Mở `https://IP_SERVER:8888` để xem Dashboard. Thay cổng nếu đã sửa.
Remote cần phiên desktop đã đăng nhập và mở khóa. Hỗ trợ X11 và GNOME Wayland.

## Dừng chương trình đang chạy

Trong thư mục nguồn mới trên máy cần dừng, chạy

```bash
sudo bash uninstall-linux.sh --stop
```

Lệnh này dừng dịch vụ và helper FactoryMonitor trên máy đó, giữ nguyên dữ liệu.
Dịch vụ có thể chạy lại sau khi khởi động máy hoặc đăng nhập desktop.

## Gỡ sạch để cài mới

Sao lưu dữ liệu cần giữ trước khi chạy

```bash
sudo bash uninstall-linux.sh
```

Nhập `XOA` để xác nhận. Script dừng FactoryMonitor, gỡ dịch vụ, xóa chương trình,
cấu hình và dữ liệu FactoryMonitor trên máy đó. Trên Server, script xóa cơ sở dữ liệu
PostgreSQL `factorymonitor` và vai trò tương ứng. Thao tác không thể hoàn tác.
PostgreSQL và các gói hệ điều hành dùng chung được giữ lại.

Có thể dùng `sudo bash uninstall-linux.sh --yes` để gỡ mà không hỏi lại.
Sau khi gỡ Server, dùng file `factorymonitor.conf` mới được tạo khi cài lại.

Nếu thư mục nguồn không chuyển được vào Thùng rác do tệp `__pycache__` thuộc root,
trên máy trạm có thể trả quyền sở hữu cho người đang dùng Terminal

```bash
sudo chown -R -h -- "$(id -u):$(id -g)" "$HOME/Downloads/FactoryMonitor-Source"
```

Sau đó xóa thư mục nguồn bằng trình quản lý tệp. Nếu cần gỡ chương trình đã cài,
chạy `uninstall-linux.sh` trước khi xóa thư mục nguồn.

Xem `docs/DEPLOYMENT.md` để biết thêm cách vận hành.
