# Fujifilm X-T30 (Đời 1) — Bản Mod Mở Rộng Film Recipe (SD-Boot)

Bản mod giúp máy ảnh **Fujifilm X-T30 đời 1 (Firmware gốc 2.01)** có thêm các giả lập màu phim mới, **LOAD RECIPE** (54 recipe có sẵn + đọc thư mục `RECIPES` trên thẻ, nạp thẳng vào `C1–C7`), **Clarity**, **hạt lớn (Grain Large)**, lưu được **WB Shift (R/B)** và **Color Chrome FX Blue** riêng cho từng công thức (`C1–C7`), chỉnh **Highlight/Shadow** bước `0.5`.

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
1. Vào mục **Releases** ở cột bên phải của trang GitHub này (hoặc bấm vào phiên bản mới nhất **`v2.03`**).
2. Tải file nén **`XT30-v2.03.zip`** về máy tính hoặc điện thoại.
3. Giải nén file `.zip`, trong thư mục **`CHEP-VAO-THE`** có:
   - `ffboot.bin`
   - `ffinit.bin`
   - thư mục `RECIPES` (54 recipe)

### Bước 3: Chép vào thẻ nhớ
- Chép **toàn bộ nội dung thư mục `CHEP-VAO-THE`** (`ffboot.bin`, `ffinit.bin` và thư mục `RECIPES`) vào **thư mục gốc** của thẻ nhớ SD (mở thẻ nhớ lên rồi dán thẳng vào ngoài cùng, **không** bỏ vào thư mục con `DCIM` hay thư mục khác).
- Hướng dẫn dùng LOAD RECIPE, nạp recipe vào `C1–C7`, Clarity, hạt lớn, thêm/xoá recipe: file `KHONG-CAN-CHEP-VAO-THE/HUONG-DAN.md` trong file zip.

### Bước 4: Bật máy ảnh (SD-Boot)
1. Cắm thẻ nhớ vừa chép vào máy ảnh X-T30.
2. Thực hiện thao tác khởi động SD-Boot: giữ phím thùng rác + bánh răng ở mặt màn hình máy rồi gạt công tắc mở và thả tay ra.
3. Máy sẽ mất 5s để lên nguồn, nếu không thực hiện thao tác giữ phím máy sẽ về bản firmware gốc.

> [!TIP]
> **Lưu ý khi dùng:**
> - Sẽ có thể gặp tình trạng lỗi khiến máy bị lag, ccần **tháo pin ra lắp lại** là máy hoạt động bình thường nhưng sẽ mất hết setting của máy.
> - Đảm bảo không có file nào với đuôi .DAT ở bên ngoài cùng của thẻ nhớ.
> - Trước khi bật máy **không có thẻ mod**: đặt film về loại gốc (PROVIA…), FX BLUE = OFF, GRAIN EFFECT = OFF hoặc một lựa chọn SMALL.

---

### Lịch sử phiên bản

| Phiên bản | Tính năng chính | Trạng thái |
|---|---|---|
| **`v2.03`** *(Mới nhất)* | **+ LOAD RECIPE** trong `I.Q.`: 54 recipe có sẵn (bộ FujiMod) + đọc thư mục `RECIPES` trên thẻ (tự thêm/xoá file `.JSN`, tối đa 64, tên đầy đủ).<br>**+ Nạp recipe vào `C1–C7`**: dòng `LOAD RECIPE` trong `EDIT/SAVE CUSTOM SETTING`, lưu bằng `SAVE CHANGES? → OK`, ô **tự đổi tên** theo recipe.<br>**+ CLARITY (`−5 … +5`)** trong `I.Q.` và `C1–C7` (bộ lọc phần mềm, thay cho Smooth Skin).<br>**+ Hạt lớn** trong `GRAIN EFFECT`: `STRONG/WEAK × LARGE/SMALL`, phần cứng, thông số X-T4 (theo xt3-cfw).<br>**− Bỏ Smooth Skin Effect.** | Đã kiểm chứng trên máy thật |
| **`v2.02`** | **+ Smooth Skin Effect (`OFF / WEAK / STRONG`)**<br>• Làm mịn da tự nhiên, giữ nét tóc/mắt/lông mày và màu sắc gốc.<br>• Có sẵn trong `I.Q.` và lưu riêng theo từng Recipe `C1–C7`.<br>• Hỗ trợ cả chụp JPEG trực tiếp và RAW Conversion. | Đã kiểm chứng trên máy thật |
| **`v2.01`** | **+ Bước nhảy `0.5` cho Highlight & Shadow Tone (`-2.0` đến `+4.0`, 13 mức)**<br>• Hoạt động đồng bộ ở `I.Q.`, `Q` Menu (có icon `.5`), `C1–C7`, EXIF và RAW Conversion. | Đã kiểm chứng trên máy thật |
| **`v1.0`** | **+ Hoàn thiện lưu Film Recipe (`C1–C7`)**<br>• Lưu riêng **WB Mode + WB Shift (R/B)** cho từng slot `C1–C7` (đủ 14 chế độ WB).<br>• Mở khóa bảng chỉnh **2D WB Shift (R/B)** ngay bên trong `EDIT/SAVE CUSTOM SETTING`.<br>• Thêm **Color Chrome FX Blue** vào `EDIT/SAVE CUSTOM SETTING` và sửa lỗi gạt trái bị nhảy menu. | Đã kiểm chứng trên máy thật |
| **`v0.0` (Nền tảng)** | **Từ `xt30-sd-lab` gốc**<br>• Mở khóa **Classic Neg.**, **ETERNA Bleach Bypass**, **Nostalgic Neg.**, **REALA ACE**, **FX Blue** (menu chính & Q Menu), **AWB Priority**. | Nền tảng gốc |

---

## Ghi công

- Nền tảng SD-boot gốc: **[greent0r/xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab)** (MIT License)
- Tài liệu nghiên cứu X-T30 FW 2.01 và bộ 54 recipe: **[justjake/fujimod](https://github.com/justjake/fujimod)** (tác giả từng recipe trong `RECIPES-CREDITS.md`)
- Hạt lớn (Grain Large): **[johnborillo/xt3-cfw](https://github.com/johnborillo/xt3-cfw)** (MIT License)
- Giấy phép mã nguồn: [LICENSE](LICENSE) (MIT). Không phân phối file `.DAT` gốc của Fujifilm trong kho mã nguồn.
