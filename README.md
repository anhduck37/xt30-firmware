# Fujifilm X-T30 (Đời 1) — Bản Mod Mở Rộng Film Recipe (SD-Boot)

Bản mod giúp máy ảnh **Fujifilm X-T30 đời 1 (Firmware gốc 2.01)** có thêm các giả lập màu phim mới, lưu được **WB Shift (R/B)** và **Color Chrome FX Blue** riêng cho từng công thức (`C1–C7`), chỉnh **Highlight/Shadow** bước `0.5`, và **Smooth Skin Effect** như các máy đời mới.

> [!IMPORTANT]
> **An toàn cho máy ảnh:**
> - Bản mod chạy qua thẻ nhớ (**SD-Boot**): chỉ nạp tạm vào RAM khi bật máy bằng thẻ nhớ mod, **không can thiệp bộ nhớ trong (NAND/ROM)** của máy ảnh.
> - Tháo thẻ nhớ mod ra (hoặc dùng thẻ nhớ bình thường), máy ảnh sẽ quay về firmware gốc hoàn toàn như ban đầu.
> - Chỉ dùng cho **X-T30 đời 1 đang ở Firmware 2.01**.
> - Có thể xảy ra tình trạng treo máy phải tháo pin để tắt máy khiến mất các cài đặt trong máy, nên lưu lại cài đặt trước khi thực hiện.

---

## Hướng dẫn cài đặt & sử dụng (Dành cho mọi người)

Bạn **không cần biết lập trình**, chỉ cần làm đúng 4 bước sau:

### Bước 1: Chuẩn bị
- Một máy ảnh **Fujifilm X-T30 đời 1** (kiểm tra trong máy đang ở **FW 2.01**).
- Một **thẻ nhớ SD phụ** đã định dạng **FAT32** (nên sao lưu ảnh cũ trước khi làm).

### Bước 2: Tải file bản mới nhất
1. Vào mục **Releases** ở cột bên phải của trang GitHub này (hoặc bấm vào phiên bản mới nhất **`v2.02`**).
2. Tải file nén **`XT30-v2.02.zip`** về máy tính hoặc điện thoại.
3. Giải nén file `.zip`, bạn sẽ thấy 2 file:
   - `ffboot.bin`
   - `ffinit.bin`

### Bước 3: Chép vào thẻ nhớ
- Chép **cả 2 file `ffboot.bin` và `ffinit.bin`** vào **thư mục gốc** của thẻ nhớ SD (tức là mở thẻ nhớ lên rồi dán thẳng vào ngoài cùng, **không** bỏ vào thư mục con `DCIM` hay thư mục khác).

### Bước 4: Bật máy ảnh (SD-Boot)
1. Cắm thẻ nhớ vừa chép vào máy ảnh X-T30.
2. Thực hiện thao tác khởi động SD-Boot: giữ phím thùng rác + bánh răng ở mặt màn hình máy rồi gạt công tắc mở và thả tay ra.
3. Máy sẽ mất 5s để lên nguồn, nếu không thực hiện thao tác giữ phím máy sẽ về bản firmware gốc.

> [!TIP]
> **Lưu ý khi dùng:**
> - Sẽ có thể gặp tình trạng lỗi khiến máy bị lag, ccần **tháo pin ra lắp lại** là máy hoạt động bình thường nhưng sẽ mất hết setting của máy.
> - Đảm bảo không có file nào với đuôi .DAT ở bên ngoài cùng của thẻ nhớ.

---

### Lịch sử phiên bản

| Phiên bản | Tính năng chính | Trạng thái |
|---|---|---|
| **`v2.02`** *(Mới nhất)* | **+ Smooth Skin Effect (`OFF / WEAK / STRONG`)**<br>• Làm mịn da tự nhiên, giữ nét tóc/mắt/lông mày và màu sắc gốc.<br>• Có sẵn trong `I.Q.` và lưu riêng theo từng Recipe `C1–C7`.<br>• Hỗ trợ cả chụp JPEG trực tiếp và RAW Conversion. | Đã kiểm chứng trên máy thật |
| **`v2.01`** | **+ Bước nhảy `0.5` cho Highlight & Shadow Tone (`-2.0` đến `+4.0`, 13 mức)**<br>• Hoạt động đồng bộ ở `I.Q.`, `Q` Menu (có icon `.5`), `C1–C7`, EXIF và RAW Conversion. | Đã kiểm chứng trên máy thật |
| **`v1.0`** | **+ Hoàn thiện lưu Film Recipe (`C1–C7`)**<br>• Lưu riêng **WB Mode + WB Shift (R/B)** cho từng slot `C1–C7` (đủ 14 chế độ WB).<br>• Mở khóa bảng chỉnh **2D WB Shift (R/B)** ngay bên trong `EDIT/SAVE CUSTOM SETTING`.<br>• Thêm **Color Chrome FX Blue** vào `EDIT/SAVE CUSTOM SETTING` và sửa lỗi gạt trái bị nhảy menu. | Đã kiểm chứng trên máy thật |
| **`v0.0` (Nền tảng)** | **Từ `xt30-sd-lab` gốc**<br>• Mở khóa **Classic Neg.**, **ETERNA Bleach Bypass**, **Nostalgic Neg.**, **REALA ACE**, **FX Blue** (menu chính & Q Menu), **AWB Priority**. | Nền tảng gốc |

---

## Dành cho nhà phát triển (Tự build từ mã nguồn)

Nếu bạn muốn tự chỉnh sửa code và build lại `ffboot.bin` / `ffinit.bin`:
1. Tạo bộ nền `XT30-SD/` từ 4 file `.DAT` chính chủ của Fujifilm theo [docs/BUILD.md](docs/BUILD.md).
2. Cài Python 3.11+ kèm `unicorn` và `keystone-engine`.
3. Chạy lệnh build bản mới nhất:
   ```powershell
   python build_v202.py
   ```
   File đầu ra nằm tại `XT30-SD-v2.02/ffboot.bin` và `XT30-SD-v2.02/ffinit.bin`.

### Checksum tham chiếu (`v2.02`)
- `ffboot.bin` (`29,716,480` bytes) — SHA-256: `0b0b20ef48b507e41b8fa0ce2a771c2a502535ff67b329836d24c99f571e3d53`
- `ffinit.bin` (`40,808` bytes) — SHA-256: `49bf184f80318d474a06a7fd2586858d9dbc4527ded7420bf87f3ae8047585d6`

### Tài liệu kỹ thuật & Ghi công
- Ngữ cảnh phát triển & bản đồ bộ nhớ cho các bản `v2.03+`: [docs/DEV_CONTEXT.md](docs/DEV_CONTEXT.md)
- Nền tảng SD-boot gốc: **[greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab)** (MIT License)
- Tài liệu nghiên cứu X-T30 FW 2.01: **[justjake/fujimod](https://github.com/justjake/fujimod)**
- Giấy phép mã nguồn: [LICENSE](LICENSE) (MIT). Không phân phối file `.DAT` gốc của Fujifilm trong kho mã nguồn.
