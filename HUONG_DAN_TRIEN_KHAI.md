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

## Tự động hóa ứng dụng

Điền vào `factorymonitor.conf` trước khi cài máy trạm. Dùng đường dẫn tuyệt đối trên máy trạm. Ví dụ:

```ini
MAIN_APP=/home/son/Desktop/Editor.desktop
UPDATE_APP=/home/son/Desktop/EditorUpdate.desktop
MAIN_EXECUTABLE=/opt/editor/editor
MAIN_WINDOW_TITLE=Editor
```

`MAIN_WINDOW_TITLE` là tiêu đề chính xác của cửa sổ chính. Với launcher mở qua script, điền `MAIN_EXECUTABLE` bằng đường dẫn chương trình GUI sở hữu cửa sổ. Với launcher gọi trực tiếp chương trình GUI, có thể để trống trường này. Máy đã có phiên bản hỗ trợ tự động hóa đọc bốn trường trên từ `/etc/factorymonitor/apps.conf` mỗi lần chạy tác vụ.

Trong Dashboard, mở **Tự động hóa**, bấm **Thêm tính năng**, nhập tên case rồi thêm từng bước Mở ứng dụng, Đóng ứng dụng hoặc Chờ cửa sổ. Nhập mã ứng dụng cho mỗi bước và dùng các nút mũi tên để đổi thứ tự. Bước cuối xác nhận cửa sổ chính. Có thể nhập tiêu đề ngay trên web. Để thêm ứng dụng ngoài MAIN_APP và UPDATE_APP, khai báo mã riêng như APP_INSPECTOR=/opt/inspector/inspector trong factorymonitor.conf trước khi cài hoặc trong /etc/factorymonitor/apps.conf trên máy đã cài. Bấm vào tên tác vụ để chọn máy và chạy. Helper chạy trong phiên desktop của người dùng. Tác vụ đóng tiến trình của ứng dụng và các tiến trình con, gồm terminal chạy dưới ứng dụng. Terminal do dịch vụ riêng quản lý có thể nằm ngoài cây tiến trình này.

Agent chờ tối đa 20 giây cho bước đóng và 120 giây cho cửa sổ chính. Ứng dụng phải cung cấp cửa sổ qua AT-SPI. Tác vụ cập nhật chỉ gọi ứng dụng cập nhật và chờ nó tự mở lại ứng dụng chính.
