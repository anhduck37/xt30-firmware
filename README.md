# Fujifilm X-T30 (v1) SD-Boot Custom Recipes Mod (FW 2.01)

Dự án mở rộng firmware **SD-boot** (chỉ nạp vào RAM từ thẻ nhớ, **không ghi đè NAND/ROM** của máy ảnh) dành cho **Fujifilm X-T30 đời 1 (X-Trans IV / X-Processor 4, Firmware gốc 2.01)**, phát triển trên nền tảng [greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab) và tham khảo kiến thức từ [justjake/fujimod](https://github.com/justjake/fujimod).

> [!WARNING]
> **An toàn & Miễn trừ trách nhiệm:**
> - Chỉ chạy qua cơ chế **SD-boot** (chép `ffboot.bin` + `ffinit.bin` vào thẻ nhớ phụ định dạng **FAT32**). Tuyệt đối không tạo/chạy file `.DAT` flash vào bộ nhớ trong.
> - Chỉ sử dụng cho **X-T30 đời 1 (FW 2.01)**. Luôn sao lưu cài đặt máy trước khi thử nghiệm và sử dụng trên thẻ nhớ riêng.

---

## Tính năng đã hoàn thành & Kiểm chứng thực tế trên máy (Nhóm 1 — v4)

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
   ```powershell
   python build_nhom1.py
   ```
   Script sẽ tự động:
   - Kiểm tra SHA-256 của cặp `XT30-SD/` nền.
   - Áp dụng bản vá `xt30_custom_recipes.py` và kiểm tra diff nghiêm ngặt.
   - Chạy **8 bộ test giả lập ARM (Unicorn)** + kiểm tra hồi quy FX Blue / AWB Priority + xác minh checksum fast-loader ARM.
   - Xuất cặp file kết quả ra `XT30-SD-Nhom1/ffboot.bin` và `XT30-SD-Nhom1/ffinit.bin`.
4. Chép **`ffboot.bin`** và **`ffinit.bin`** vào **thư mục gốc** của thẻ SD FAT32.
5. Bật máy ảnh X-T30 bằng chế độ SD-boot (tham khảo [docs/USAGE.md](docs/USAGE.md)).

### Checksum tham chiếu (Nhóm 1 — v4)
- `ffboot.bin`: `29,716,480` bytes | SHA-256: `d91125545194bb881e1ca93e3943733fe5d83e933845f5d8fc0c398c2f8eef25`
- `ffinit.bin`: `40,808` bytes | SHA-256: `fcbe7ae9efc4234ec3c919302bd0663661d6e5dea262678ff1fee1cdc6e8fe39`

---

## Cấu trúc mã nguồn chính
- `generator/engine/xt30_custom_recipes.py`: Toàn bộ hook C1–C7 FX Blue, WB Shift, Dirty Check, Edit Custom UI và các hàm kiểm thử Unicorn.
- `build_nhom1.py`: Script build, kiểm tra diff, chạy Unicorn test suite và đóng gói `ffboot.bin` / `ffinit.bin`.
- `docs/` & `generator/`: Tài liệu và bộ generator gốc từ `xt30-sd-lab`.

## Ghi công & Bản quyền (Credits & License)
- Nền tảng SD-boot, mở khóa Film Simulation, FX Blue và AWB Priority: **[greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab)** (MIT License).
- Tài liệu nghiên cứu X-T30 FW 2.01 & hàm hệ thống: **[justjake/fujimod](https://github.com/justjake/fujimod)**.
- Mã nguồn công cụ và tài liệu trong repo này tuân theo [LICENSE](LICENSE) (MIT). Không phân phối firmware gốc `.DAT` của Fujifilm trong kho mã nguồn.
