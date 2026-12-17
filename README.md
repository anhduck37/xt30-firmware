# Fujifilm X-T30 (v1) SD-Boot Custom Recipes Mod (FW 2.01)

Dự án mở rộng firmware **SD-boot** (chỉ nạp vào RAM từ thẻ nhớ, **không ghi đè NAND/ROM** của máy ảnh) dành cho **Fujifilm X-T30 đời 1 (X-Trans IV / X-Processor 4, Firmware gốc 2.01)**, phát triển trên nền tảng [greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab) và tham khảo kiến thức từ [justjake/fujimod](https://github.com/justjake/fujimod).

> [!WARNING]
> **An toàn & Miễn trừ trách nhiệm:**
> - Chỉ chạy qua cơ chế **SD-boot** (chép `ffboot.bin` + `ffinit.bin` vào thẻ nhớ phụ định dạng **FAT32**). Tuyệt đối không tạo/chạy file `.DAT` flash vào bộ nhớ trong.
> - Chỉ sử dụng cho **X-T30 đời 1 (FW 2.01)**. Luôn sao lưu cài đặt máy trước khi thử nghiệm và sử dụng trên thẻ nhớ riêng.

---

## Tính năng đã hoàn thành & Kiểm chứng thực tế trên máy

### `v2.02` — Smooth Skin Effect (`OFF / WEAK / STRONG`)
- Bổ sung bộ lọc làm mịn da giữ chi tiết biên **Smooth Skin Effect** (`OFF`, `WEAK`, `STRONG`) theo chuẩn **pure ARMv7 integer** (không dùng VFP/NEON để tương thích tuyệt đối với task RTOS `recbfCompress` trên X-T30).
- Sử dụng bộ lọc song phương tách 2 chiều 5-tap (`bilateral YUV422`) chỉ xử lý kênh sáng `Y` trong vùng da dựa trên ngưỡng `Cb/Cr`, giữ nguyên hoàn toàn màu sắc (`Cb/Cr`), độ nét tóc/lông mày/mắt và hậu cảnh; hỗ trợ cả **chụp JPEG trực tiếp** lẫn **RAW Conversion** (`0x01E553EC -> UniJpeg 0x01DFE79C`).
- Tích hợp đầy đủ vào **Menu chính `I.Q.`**, **`EDIT/SAVE CUSTOM SETTING` (`C1–C7`)**, **lưu/gọi/copy/reset Recipe**, **Dirty Check**, và lưu trữ bền vững chuẩn **Stock-Safe** (`+0xA8..+0xAF`, magic `"SSK1"`, không ảnh hưởng NVRAM gốc).

### `v2.01` — Bước nhảy `0.5` cho Highlight Tone & Shadow Tone (`-2.0` đến `+4.0`, 13 mức)
- Mở rộng đầy đủ **13 mức** (`+4, +3.5, +3, +2.5, +2, +1.5, +1, +0.5, 0, -0.5, -1, -1.5, -2`) tương tự X-T30 II trên cả **Highlight Tone** (`0x0311`) và **Shadow Tone** (`0x0313`).
- Hoạt động đồng bộ ở **Menu chính `I.Q.`**, **`Q` Menu** (kèm 6 icon vector GVFF mới `0x0D2F..0x0D34`), **`EDIT/SAVE CUSTOM SETTING` (`C1–C7`)**, **lưu/gọi Recipe**, **EXIF x10**, **RAF/RAW Conversion**, và **nội suy đường cong 40 điểm `ISP_TONE_CURVE`** (`0x01D02890`).
- Lưu trạng thái nửa bước an toàn trong vùng sidecar RAM (`0x017C7934`), giữ nguyên byte gốc `0..6` trong NVRAM, tránh 2 sentinel nội bộ `9, 10` của `UI:AUTOSET` (`0x00F26D40`) bằng dải mã `11..16`.

### `v1.0` (Nhóm 1 — v4) — Custom Recipes (`C1–C7`) & UI Fixes

Nền tảng gốc `xt30-sd-lab` đã mở khóa **Classic Neg.**, **ETERNA Bleach Bypass**, **Nostalgic Neg.**, **REALA ACE**, **Color Chrome FX Blue** (menu chính & Q Menu) và **AWB Priority**. Bản mod này giải quyết triệt để các thiếu sót lớn nhất khi dùng **Film Recipe (C1–C7)**:

1. **Lưu & gọi độc lập `WB Mode` + `WB Shift (R/B)` cho từng Recipe (`C1–C7`):**
   - Hỗ trợ đầy đủ cả **14 WB Mode** (`0..13`, bao gồm Auto, White Priority, Ambience Priority, Kelvin, Custom 1–3, v.v.).
   - Lưu trong vùng đệm mở rộng của từng slot `C1–C7` trên RAM settings, không làm xáo trộn 28 thuộc tính gốc của slot.
   - Mở khóa lưới **2D `WB SHIFT (R/B)`** trực tiếp ngay bên trong **`EDIT/SAVE CUSTOM SETTING -> C1..C7 -> WHITE BALANCE`** (cho cả 13 chế độ WB và toàn bộ 31 mức nhiệt độ K), hỗ trợ quay về đúng menu chỉnh Recipe bằng nút `OK` / `BACK`.
2. **Lưu & gọi độc lập `Color Chrome FX Blue` cho từng Recipe (`C1–C7`):**
   - Bổ sung dòng **`COLOR CHROME FX BLUE`** ngay bên dưới `COLOR CHROME EFFECT` trong **`EDIT/SAVE CUSTOM SETTING -> C1..C7`**.
   - Lưu/gọi/reset/copy sạch sẽ giữa `C1–C7` và đồng bộ biến cache live `0x014D1100`.
3. **Mở rộng kiểm tra thay đổi (`Dirty Check`):**
   - Chỉ cần đổi riêng `Color Chrome FX Blue` hoặc chỉ đổi riêng `WB Shift (R/B)` (không cần đổi WB Mode), máy vẫn nhận diện thay đổi và hiện thông báo **`SAVE CHANGES?`** khi thoát `EDIT/SAVE CUSTOM SETTING`.
4. **Sửa lỗi UI gạt TRÁI trên `COLOR CHROME FX BLUE`:**
   - Khắc phục lỗi có sẵn của `xt30-sd-lab` ở cả **Menu chính `I.Q.`** lẫn **`EDIT/SAVE CUSTOM SETTING`** (nâng giới hạn `prop` trong trình đọc cache menu `0x00F21940` từ `0x065D` lên `0x0684`), giúp thao tác gạt cần gạt sang TRÁI quay đúng về dòng `COLOR CHROME FX BLUE` thay vì nhảy ra cột `I.Q.` ngoài cùng.

---

## Cách sử dụng (Dành cho người dùng cuối)

1. Chuẩn bị một **thẻ nhớ SD phụ** định dạng **FAT32** (chưa từng cài mod hoặc đã sao lưu ảnh).
2. Đầu tiên, tạo cặp file SD-boot nền `xt30-sd-lab` theo hướng dẫn gốc tại [docs/BUILD.md](docs/BUILD.md) bằng `Generate-XT30.cmd` và 4 file firmware chính chủ từ Fujifilm (`FWUP0019.DAT`, `FWUP0020.DAT`, `FWUP0024.DAT`, `FWUP0037.DAT`), đặt kết quả vào thư mục `XT30-SD/`.
3. Chạy script build bản mod (yêu cầu Python 3.11+ có `unicorn` và `keystone-engine`):
   - **Bản `v2.02` (mới nhất — tích lũy `v1.0` + `v2.01` + Smooth Skin Effect):**
     ```powershell
     python build_v202.py
     ```
     Xuất cặp file kết quả ra `XT30-SD-v2.02/ffboot.bin` và `XT30-SD-v2.02/ffinit.bin`.
   - **Bản `v2.01` (`v1.0` + Highlight/Shadow `0.5`-step `-2.0..+4.0`):**
     ```powershell
     python build_v201.py
     ```
     Xuất cặp file kết quả ra `XT30-SD-v2.01/ffboot.bin` và `XT30-SD-v2.01/ffinit.bin`.
   - **Bản `v1.0` (chỉ Nhóm 1 v4):**
     ```powershell
     python build_nhom1.py
     ```
     Xuất cặp file kết quả ra `XT30-SD-Nhom1/ffboot.bin` và `XT30-SD-Nhom1/ffinit.bin`.
4. Chép **`ffboot.bin`** và **`ffinit.bin`** vào **thư mục gốc** của thẻ SD FAT32.
5. Bật máy ảnh X-T30 bằng chế độ SD-boot (tham khảo [docs/USAGE.md](docs/USAGE.md)).

### Checksum tham chiếu
- **`v2.02` (`XT30-SD-v2.02/` — bản mới nhất, đã kiểm chứng máy thật):**
  - `ffboot.bin`: `29,716,480` bytes | SHA-256: `0b0b20ef48b507e41b8fa0ce2a771c2a502535ff67b329836d24c99f571e3d53`
  - `ffinit.bin`: `40,808` bytes | SHA-256: `49bf184f80318d474a06a7fd2586858d9dbc4527ded7420bf87f3ae8047585d6`
- **`v2.01` (`XT30-SD-v2.01/`):**
  - `ffboot.bin`: `29,716,480` bytes | SHA-256: `9157650e2a6f50f6f92d50a747073e560422db1d8e59fff138ebc3a90a85637d`
  - `ffinit.bin`: `40,808` bytes | SHA-256: `bf88cd116ddb5f6a93204467379a0823144d1b040d99177b9d12f319d9afd527`
- **`v1.0` (Nhóm 1 — v4, `XT30-SD-Nhom1/`):**
  - `ffboot.bin`: `29,716,480` bytes | SHA-256: `d91125545194bb81e1ca93e3943733fe5d83e933845f5d8fc0c398c2f8eef25`
  - `ffinit.bin`: `40,808` bytes | SHA-256: `fcbe7ae9efc4234ec3c919302bd0663661d6e5dea262678ff1fee1cdc6e8fe39`

---

## Cấu trúc mã nguồn chính
- `generator/engine/xt30_smooth_skin.py`: Smooth Skin Effect (`OFF/WEAK/STRONG`) bằng bộ lọc song phương pure-ARMv7 integer trên YUV422, tích hợp I.Q. Menu, Edit/Save `C1–C7`, Dirty Check và test Unicorn (`FPEXC=0`).
- `generator/engine/xt30_tone_half_step.py`: Mở rộng Highlight/Shadow Tone `0.5`-step (`-2.0..+4.0`, 13 mức), Q Menu GVFF icons, ISP 40-point interpolation, RAW develop và 12 bài test Unicorn.
- `generator/engine/xt30_custom_recipes.py`: Toàn bộ hook C1–C7 FX Blue, WB Shift, Dirty Check, Edit Custom UI và các hàm kiểm thử Unicorn.
- `build_v202.py` / `build_v201.py` / `build_nhom1.py`: Script build, kiểm tra diff, chạy Unicorn test suite và đóng gói `ffboot.bin` / `ffinit.bin`.
- `docs/DEV_CONTEXT.md`: Tài liệu ngữ cảnh kỹ thuật, bản đồ cấp phát bộ nhớ và lộ trình phát triển `v2.03+`.
- `docs/` & `generator/`: Tài liệu và bộ generator gốc từ `xt30-sd-lab`.

## Ghi công & Bản quyền (Credits & License)
- Nền tảng SD-boot, mở khóa Film Simulation, FX Blue và AWB Priority: **[greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab)** (MIT License).
- Tài liệu nghiên cứu X-T30 FW 2.01 & hàm hệ thống: **[justjake/fujimod](https://github.com/justjake/fujimod)**.
- Mã nguồn công cụ và tài liệu trong repo này tuân theo [LICENSE](LICENSE) (MIT). Không phân phối firmware gốc `.DAT` của Fujifilm trong kho mã nguồn.
