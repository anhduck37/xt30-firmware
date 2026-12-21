## X-T30 (đời 1, FW 2.01) — v2.03

Tải **`XT30-v2.03.zip`**, giải nén, chép **toàn bộ nội dung thư mục `CHEP-VAO-THE`** (gồm `ffboot.bin`,
`ffinit.bin` và thư mục `RECIPES`) vào thư mục gốc thẻ SD. Bật máy như cũ: giữ thùng rác + bánh răng,
gạt công tắc, thả tay. Hướng dẫn đầy đủ: `KHONG-CAN-CHEP-VAO-THE/HUONG-DAN.md` trong file zip.

### Thay đổi so với v2.02

**Mới**
- **LOAD RECIPE** trong `I.Q.`: chọn một recipe là máy đặt ngay film, DR, WB (Kelvin, shift R/B), Highlight,
  Shadow, Color, Sharpness, NR, Grain, Color Chrome, FX Blue, Clarity.
  - Có sẵn **54 recipe** (bộ recipe của FujiMod, tác giả và nguồn trong `RECIPES-CREDITS.md`).
  - Đọc thư mục **`RECIPES`** trên thẻ mỗi lần bật máy: tự thêm/xoá/sửa file `.JSN` định dạng FujiMod,
    tối đa 64 recipe, tên đầy đủ, xếp A→Z.
- **Nạp recipe vào C1–C7**: trong `EDIT/SAVE CUSTOM SETTING → Cn`, dòng `LOAD RECIPE` ngay dưới
  `SAVE CURRENT SETTINGS`; chọn recipe rồi `BACK → OK` ở hộp `SAVE CHANGES?` là ô được lưu và **tự đổi tên**
  theo recipe.
- **CLARITY (−5 … +5)** trong `I.Q.` và `C1–C7`, lưu theo từng ô, nạp theo recipe. Bộ lọc phần mềm (X-T30
  đời 1 không có Clarity phần cứng), đã tối ưu để không làm chậm việc lưu ảnh.
- **Hạt lớn trong GRAIN EFFECT**: `STRONG LARGE / STRONG SMALL / WEAK LARGE / WEAK SMALL / OFF`, dùng bộ tạo
  hạt phần cứng của máy với thông số hạt lớn của X-T4 (cách làm của xt3-cfw). Lưu theo từng ô, nạp theo
  recipe (`"grain_size": "large"`).

**Thay đổi**
- **Smooth Skin Effect bị bỏ**, dòng của nó trong `I.Q.` / `C1–C7` giờ là `CLARITY`. Ô C nào đã lưu Smooth
  Skin WEAK/STRONG sẽ hiện CLARITY +1/+2.

### Lưu ý
- Trước khi bật máy **không có thẻ mod**: đặt film về loại gốc (PROVIA…), FX BLUE = OFF, GRAIN EFFECT = OFF
  hoặc một lựa chọn SMALL.
- Ô GRAIN trên menu Q chỉ hiện WEAK/STRONG (không hiện LARGE).
- LOAD RECIPE không đặt ISO và bù sáng.

### Trạng thái kiểm chứng
| Tính năng | Trạng thái |
|---|---|
| LOAD RECIPE (54 recipe) | Đã chạy trên máy thật |
| Nạp recipe vào C1–C7 + tự đổi tên | Đã chạy trên máy thật |
| Đọc thư mục RECIPES trên thẻ | Đã chạy trên máy thật |
| CLARITY (−5 … +5) | Đã chạy trên máy thật; tốc độ lưu ảnh như khi CLARITY = 0 |
| Hạt lớn (GRAIN EFFECT 5 lựa chọn) | Đã chạy trên máy thật |

### Ghi công
Bộ recipe từ [FujiMod](https://github.com/justjake/fujimod) (tác giả từng recipe trong `RECIPES-CREDITS.md`);
hạt lớn theo [xt3-cfw](https://github.com/johnborillo/xt3-cfw) (MIT); nền SD-boot từ
[xt30-sd-lab](https://github.com/greent0r/xt30-sd-lab).
