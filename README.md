# Taskbar Hero AFK Optimizer

> Công cụ tối ưu phần cứng thông minh cho Windows 10/11 khi treo game **TBH: Task Bar Hero** dài giờ (đi học, đi ngủ), giúp giảm tối đa nhiệt độ CPU/GPU, tiết kiệm điện năng, hạn chế hao mòn quạt & pin — và **khôi phục 100% trạng thái ban đầu** chỉ với một nút bấm.

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B%20(Zero%20Dependencies)-3776AB?style=flat-square&logo=python)
![Architecture](https://img.shields.io/badge/Layout-src%2F%20Package-5B9BD5?style=flat-square)

---

## Tại sao cần công cụ này?

Dù **Taskbar Hero** là game pixel treo trên thanh Taskbar, game chạy trên **Unity Engine** và vẽ overlay liên tục qua Windows DWM. Trên laptop gaming (đặc biệt ở chế độ **dGPU-Only** với màn hình tần số quét cao), việc để mặc định khi treo máy 8–12 tiếng/ngày thường khiến:

* CPU liên tục **Turbo Boost** ở xung nhịp cao dù chỉ chạy 1 tiến trình nhẹ.
* Card rời NVIDIA bị giữ ở mức xung trung bình (**P4**) và tiêu thụ 15–25 W không cần thiết.
* Các ứng dụng nền như hình nền động (**Lively Wallpaper**) vẫn render video trên GPU dù bạn đã gập nắp máy.

**Taskbar Hero AFK Optimizer** giải quyết toàn bộ các điểm nghẽn này bằng giao diện Windows 11 nền ghi tối giản, thao tác 1 nút bấm và cơ chế **sao lưu – khôi phục nguyên bản 100%**.

---

## Tính năng chính

| Thành phần tối ưu | Khi bật chế độ treo máy | Khi quay về trạng thái ban đầu |
| :--- | :--- | :--- |
| **Giới hạn hiệu năng CPU** | Tạo Power Plan riêng (`TaskbarHero AFK`) nhân bản từ plan gốc, tắt Turbo Boost (`PERFBOOSTMODE = 0`), giới hạn Max CPU (`35%–75%`, mặc định `50%`). **Giữ nguyên thời gian chờ màn hình khi sạc (AC) và hành động đóng nắp.** | Trả về đúng Power Plan gốc (ví dụ `Balanced`). |
| **Chạy game trên nhân tiết kiệm** | Tự đọc cấu trúc nhân tiết kiệm (**E-Core**) qua Win32 API `GetSystemCpuSetInformation`, ghim `TaskBarHero.exe` sang E-Core, hạ Priority `Below Normal` và bật **EcoQoS** (Windows 11). | Trả về Affinity Mask đầy đủ, Priority gốc và tắt EcoQoS. |
| **Giới hạn xung nhịp GPU NVIDIA** | Khóa trần xung GPU qua `nvidia-smi -lgc 180,<max>` (mặc định `480 MHz`, yêu cầu quyền quản trị) để hạ mạnh nhiệt độ và công suất. | Mở khóa hoàn toàn (`nvidia-smi -rgc`) về xung boost mặc định hãng. |
| **Tần số quét và độ sáng màn hình** | **Tự động nhận diện** màn laptop hay chỉ màn hình rời (`HDMI` / `DisplayPort`). Hạ tần số quét xuống **`60 Hz`** (không đổi độ phân giải/DPI nên không lệch tọa độ Macro); tự giảm độ sáng trên màn laptop hoặc hỗ trợ tùy chọn **Standby mềm** trên màn rời mà **không thay đổi timeout màn hình AC**. | Khôi phục chính xác tần số quét gốc (vd `180 Hz` / `240 Hz`, tự chọn mức cao nhất nếu bạn đã cắm/rút màn rời giữa chừng) và độ sáng gốc. |
| **Tạm đóng ứng dụng chạy nền** | Tự tạm tắt **Lively Wallpaper** (mặc định bật) và tùy chọn `Discord` / `Microsoft Edge`. Luôn giữ nguyên phần mềm điều khiển từ xa như `DeskIn`. | Tự mở lại đúng những ứng dụng đang chạy trước đó. |
| **Giữ máy tỉnh và cảnh báo nhiệt** | Bật cờ `ES_SYSTEM_REQUIRED` chống Windows Modern Standby S0 tự ngủ khi gập nắp. Hiển thị thanh nhiệt độ GPU trực tiếp kèm ngưỡng cảnh báo tùy chỉnh. | Nhả cờ `ES_SYSTEM_REQUIRED` (`ES_CONTINUOUS`). |
| **Hẹn giờ, tự tắt Macro & tắt máy an toàn** | Hỗ trợ **Đếm ngược** (`2 / 4 / 6 / 8 / 12 giờ` hoặc tùy chỉnh) và **Đúng giờ** (`HH:MM`). Đến giờ sẽ thực hiện tuần tự: **Dừng Macro → Khôi phục hệ thống → Đóng nhẹ `TaskBarHero.exe` để lưu game → Tắt máy Windows an toàn sau 30 giây** (có nút **Hủy tắt máy**). | Tự động hủy hẹn giờ nếu bạn khôi phục thủ công sớm. |

---

## Yêu cầu hệ thống

* **Hệ điều hành:** Windows 10 / Windows 11 (64-bit).
* **Python:** Python 3.10 trở lên (sử dụng thuần thư viện chuẩn + `tkinter` + Win32 `ctypes`, **không cần cài thêm gói `pip` nào**).
* **GPU (tùy chọn):** Driver NVIDIA (`nvidia-smi` trong PATH) để theo dõi và giới hạn xung nhịp GPU.
* **Quyền Administrator:** Khuyến nghị chạy với quyền quản trị (các tệp `.bat` đi kèm tự động yêu cầu UAC) để bật đầy đủ tính năng khóa xung GPU và Power Plan.

---

## Cài đặt & Sử dụng

### 1. Tải mã nguồn
```bash
git clone https://github.com/<your-username>/taskbarhero_afk_optimizer.git
cd taskbarhero_afk_optimizer
```

### 2. Mở giao diện ứng dụng (Khuyên dùng)
Nhấp đúp vào **`Start_AFK_Optimizer.bat`** ở thư mục gốc (tự nâng quyền Administrator và mở giao diện không hiện cửa sổ dòng lệnh).

Hoặc chạy trực tiếp bằng Python:
```powershell
$env:PYTHONPATH = "src"
python -m afk_optimizer
```

### 3. Dùng dòng lệnh (CLI) hoặc Windows Task Scheduler
* **Bật nhanh chế độ treo máy:** chạy `scripts\afk_on.bat` hoặc:
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli on
  ```
* **Khôi phục trạng thái ban đầu:** chạy `scripts\afk_off.bat` hoặc:
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli off
  ```
* **Khôi phục và tắt máy an toàn (chờ 30 giây):**
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli off --shutdown --delay 30
  ```
* **Xem trạng thái hiện tại dạng JSON:**
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli status
  ```

### 4. Chạy bộ kiểm thử tự động
```powershell
python -m unittest discover -s tests -v
```

---

## Cấu trúc dự án

```text
taskbarhero_afk_optimizer/
├── src/
│   └── afk_optimizer/
│       ├── __init__.py          # Khai báo phiên bản package
│       ├── __main__.py          # Điểm chạy `python -m afk_optimizer`
│       ├── core.py              # Lõi tối ưu phần cứng, telemetry và khôi phục gốc
│       ├── ui.py                # Giao diện WinUI hai khung nền ghi tối giản
│       ├── widgets.py           # Các nút bo góc, công tắc gạt và thanh đo nhiệt độ
│       └── cli.py               # Giao diện dòng lệnh (`on`, `off`, `status`)
├── scripts/
│   ├── afk_on.bat               # Shortcut 1-click quyền Admin: bật chế độ treo máy
│   └── afk_off.bat              # Shortcut 1-click quyền Admin: khôi phục ban đầu
├── tests/
│   ├── test_core.py             # Kiểm thử lõi tối ưu, khôi phục, màn rời & tắt máy an toàn
│   ├── test_cli.py              # Kiểm thử giao diện dòng lệnh (`on`, `off`, `status`)
│   ├── test_widgets.py          # Kiểm thử các thành phần giao diện WinUI
│   └── test_ui.py               # Kiểm thử cửa sổ chính, hẹn giờ, macro & telemetry
├── data/                        # (Đã gitignore) Lưu cục bộ config.json, state_backup.json, log
├── Start_AFK_Optimizer.bat      # Launcher chính 1-click quyền Admin cho GUI
├── pyproject.toml               # Cấu hình package chuẩn Python src-layout
├── .gitignore                   # Bảo vệ riêng tư tuyệt đối khi publish repo công khai
└── README.md
```

> **Riêng tư khi publish repo:** Toàn bộ dữ liệu cục bộ của máy bạn (`data/config.json`, `data/state_backup.json`, `data/afk_optimizer.log`) và các tệp tham chiếu cục bộ (`SKILL.md`) đều đã được loại trừ hoàn toàn trong `.gitignore`.

---

## Cơ chế đảm bảo an toàn phần cứng

1. **Sao lưu nguyên tử (`data/state_backup.json`):** Toàn bộ trạng thái gốc được chụp lại trước khi chỉnh bất kỳ thông số nào, và **không bao giờ bị ghi đè** khi chế độ treo máy đang bật sẵn.
2. **Không sửa đổi Power Plan gốc:** Mọi tinh chỉnh CPU chỉ áp dụng trên plan riêng `TaskbarHero AFK`.
3. **Tự hồi phục khi mất điện hoặc khởi động lại đột ngột:** Tần số quét màn hình (`ChangeDisplaySettingsW` flag `0`) và khóa xung GPU (`nvidia-smi -lgc`) đều là thiết lập tạm trong phiên nên hệ thống tự về mặc định hãng nếu khởi động lại bất ngờ.
4. **Tắt máy không làm mất dữ liệu game:** Luôn thực thi đúng thứ tự **Dừng Macro → Khôi phục phần cứng → Đóng nhẹ `TaskBarHero.exe` (không ép `/F`) → Chờ lưu đĩa/Steam Cloud → `shutdown /s /t 30` (không `/f`)**.

---

## Mẹo treo máy cùng Macro và gập nắp laptop

* Bật **chế độ treo máy** trước khoảng 3 giây rồi mới chạy Macro để tránh 1 giây chớp màn hình lúc đổi tần số quét.
* Kê cao mặt đáy laptop trên mặt phẳng cứng để khe hút gió thông thoáng khi gập nắp.
* Kiểm tra Windows đã đặt `Close lid action (Plugged in) = Do nothing` và không bật khóa màn hình tự động (Lock Screen chặn thao tác chuột/phím của Macro).
* Nếu dùng Macro (như TinyTask), chọn tệp `.exe` trong mục **Ứng dụng Macro** để công cụ tự dừng Macro trước khi khôi phục hoặc tắt máy.

---

## Miễn trừ trách nhiệm

Công cụ chỉ sử dụng các API và lệnh chính thức của Windows (`powercfg`, Win32 API, WMI) và driver NVIDIA (`nvidia-smi`), không can thiệp vào bộ nhớ hay tệp tin của game. Hãy theo dõi nhiệt độ thực tế trong vài phút đầu để chọn mức giới hạn CPU/GPU phù hợp nhất với mẫu laptop của bạn.
