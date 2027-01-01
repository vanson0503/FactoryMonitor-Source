# Cài mới FactoryMonitor 1.0.0

Server dùng Ubuntu 22.04 x86-64. Máy trạm dùng Ubuntu 26.04 x86-64.
Python 3.12 và thư viện cài đặt đã có trong source.

## Đặt giờ theo SFC

Nút **Đặt giờ tất cả máy** trên Tổng quan gửi lệnh đến từng Agent. Agent gọi
SFC theo `server/time_sync.ini` rồi đặt giờ Linux. Máy ngoại tuyến nhận lệnh
khi kết nối lại. Kết quả từng máy hiện trên Dashboard.

File `server/time_sync.ini` chứa `url` và `dut_id` của SFC, không chứa mật khẩu
sudo. Nếu lấy source từ Git, sao chép `server/time_sync.ini.example` thành
`server/time_sync.ini` và điền hai giá trị trước khi cài hoặc cập nhật Server.
Trong thư mục source hiện tại, file này đã được tạo từ `Time_set_gui_timeout`.
Mỗi máy trạm cần truy cập được URL SFC. Agent chạy bằng root để đặt giờ.

## 1. Nếu máy đã cài bản cũ

Sao lưu dữ liệu cần giữ trước. Lệnh gỡ trên Server sẽ xóa cơ sở dữ liệu,
cấu hình và dữ liệu FactoryMonitor của Server.

Trong thư mục source mới, chạy trên từng máy cần gỡ

```bash
sudo bash uninstall-linux.sh
```

Nhập `XOA` khi được hỏi. Bỏ qua bước này trên máy chưa từng cài.

## 2. Cài Server

Giải nén source vào thư mục mới. Trong thư mục `FactoryMonitor-Source`,
chạy

```bash
sudo bash install-linux-server.sh
```

Trong `factorymonitor.conf`, có thể đặt `SERVER_HOST` và `PORT` trước khi cài.
Để trống `SERVER_HOST` nếu muốn tự nhận IP LAN. Cổng mặc định là 8888.
Sau khi cài, Server điền địa chỉ, fingerprint và token vào file này.
Giữ kín file vì có token.

## 3. Cài máy trạm

Chép source đầy đủ và file `factorymonitor.conf` đã được Server điền sang máy trạm.
Trong thư mục source trên máy trạm, chạy

```bash
sudo bash install-linux-client.sh
```

Nhập tên máy trạm riêng khi được hỏi. Lặp lại trên các máy trạm khác.
Remote và tự động hóa cần phiên desktop đã đăng nhập và mở khóa.

## 4. Mở Dashboard

Mở `https://IP_SERVER:8888` trên mạng LAN. Nếu đổi cổng, dùng cổng đã chọn.
Kiểm tra máy trạm hiển thị online trước khi chạy tự động hóa.

## Cập nhật về sau

Trên Server, thay mã nguồn và tăng `VERSION` trong `client/version.py`.
Vào Dashboard → **Cập nhật** → **Cập nhật phiên bản Client**.
Máy trạm sẽ lấy bản mới khi kết nối.

Để cập nhật mã Server từ source mới, chạy `sudo bash update-linux-server.sh`
trong thư mục source mới.
Sau khi cập nhật Server, chọn **Cập nhật → Cập nhật phiên bản Client** để
máy trạm nhận Client 1.0.2 có chức năng đặt giờ.
Nếu máy trạm đang chạy Client 1.0.0, source này có Client 1.0.1. Sau khi
cập nhật Server, vào Dashboard → **Cập nhật** → **Cập nhật phiên bản Client**
để Agent đang online tải bản mới; máy offline tải khi kết nối lại.

## Dừng dịch vụ

```bash
sudo bash uninstall-linux.sh --stop
```

Lệnh này giữ nguyên dữ liệu.

## Máy trạm được sao chép sau khi cài

Khi cài, Agent lưu dấu UUID phần cứng và MAC cố định trong
`/var/lib/factorymonitor/agent/config/device.json`. Trước mỗi lần chạy,
dịch vụ kiểm tra lại dấu này. Nếu khác, máy bản sao sẽ tự gỡ Agent trên
chính máy đó. Bản ghi của máy gốc trên Server được giữ nguyên.
Xem kết quả bằng `journalctl -u factorymonitor-agent -n 50 --no-pager`
và `journalctl -u 'factorymonitor-clone-cleanup-*' -n 50 --no-pager`.
Sau đó có thể cài Agent trên máy bản sao với tên mới.

Nếu cả UUID phần cứng và MAC đều được giữ nguyên khi nhân bản VM,
hệ thống không thể phân biệt hai máy. Thay card mạng hoặc đổi UUID
phần cứng trên máy gốc cũng có thể kích hoạt gỡ Agent, nên cần cài lại.

Nút **Xóa thiết bị** trong chi tiết xóa đăng ký và lịch sử tác vụ trên Server.
Mọi máy đang dùng chung UUID đó sẽ mất kết nối. File đã nhận về Server được giữ lại.
Nút này nằm ở **Tổng quan → Chi tiết máy trạm → Xóa thiết bị**, cùng hàng với
các nút Đổi tên, Khóa máy và Remote. Nút Thu hồi cũ đã được thay thế.
Nếu Server đang chạy bản cũ, chạy `sudo bash update-linux-server.sh` từ thư mục
source mới, sau đó tải lại trang Dashboard. Chỉ chép source không cập nhật
chương trình đang chạy trong `/opt/factorymonitor-server`.
Sau khi xóa trên Server, chạy lại `sudo bash install-linux-client.sh` trên
máy trạm bằng source mới. Khi được hỏi, nhập `CAI_LAI` để gỡ bản cài cũ
trên máy đó và tạo đăng ký mới.

## Xem tài nguyên ứng dụng

Trên máy trạm, dùng System Monitor để xem CPU và RAM theo tiến trình.
Trong Terminal, lấy PID bằng `pgrep -af gnome-calculator`, sau đó chạy
`ps -p PID -o pid,%cpu,%mem,rss,cmd`. Cột `rss` là RAM tính theo KiB.
Để xem Agent FactoryMonitor, dùng `systemctl status factorymonitor-agent`.

## Kiểm thử tự động hóa sau khi cài

Trên máy trạm, mở Calculator rồi kiểm tra đường dẫn ứng dụng bằng lệnh
`find /usr/share/applications -iname '*calculator*.desktop'`.
Trên Dashboard, tạo case có các bước Đóng Calculator, Mở một ứng dụng đã cài,
và Chờ cửa sổ của ứng dụng đó. Nhập đường dẫn `.desktop` tìm được trên máy
trạm và tiêu đề cửa sổ thực tế. Nếu đường dẫn không tồn tại, Dashboard sẽ
hiện bước bị lỗi và Agent sẽ không đóng ứng dụng ở bước trước.
Nếu case chỉ cần đóng Calculator, tạo một bước **Đóng ứng dụng** rồi lưu.
Agent tự đợi tối đa 20 giây để tiến trình tắt hẳn và báo thành công; không
cần thêm bước **Chờ cửa sổ**. Trạng thái **Chờ máy trạm nhận lệnh** nghĩa là
Agent chưa nhận công việc từ Server.
