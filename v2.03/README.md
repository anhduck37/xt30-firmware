# v2.03 (GitHub) = bản thử v2.13 — CLARITY nhanh hơn

- `clarity/clarity.c`: xử lý 2 điểm ảnh một lần (lệnh SIMD 16-bit ARMv6), mờ lấy mẫu mỗi 32 điểm (16 với ảnh nhỏ),
  trung bình ô lưới đọc cách một hàng: ~25 → ~14 lệnh/điểm ảnh. `apply_row` đặt ở 0x014B8F70, `clarity_pass` ở 0x014B3910.
- Build: `python build_v212.py <thư mục v2.02> <FUJIMOD/RECIPES> <thư mục ra>`.

# v2.12 — hạt lớn trong GRAIN EFFECT (5 lựa chọn)

- Thuộc tính 0x68C (GRAIN EFFECT 5 lựa chọn: 0 OFF, 1 WEAK SMALL, 2 STRONG SMALL, 3 WEAK LARGE, 4 STRONG LARGE)
  ghép từ byte GRAIN (độ mạnh lưu STRONG 0 / WEAK 1 / OFF 2, + 3·cỡ); dòng GRAIN EFFECT (I.Q. CID 0xF2, Cn khoá 6)
  mở danh sách này. 0x68B (chỉ cỡ hạt) vẫn dùng cho recipe, sao chép C1–C7, dirty check, máy ảnh.

# v2.11 — v2.10 + GRAIN SIZE (hạt lớn, từ xt3-cfw 0.2.0)

    python build_v212.py <thư mục v2.02> <FUJIMOD/RECIPES> <thư mục ra>     (cần FWUP0024.DAT của X-T4)

- `xt30_grain_size.py`: thuộc tính GRAIN SIZE 0x68B lưu chung byte GRAIN (độ mạnh + 3·cỡ, như FX Blue lưu
  trong byte Color Chrome); RAW_GET(0x31) trả độ mạnh 0..2 cho mọi chỗ gốc. Máy: gather 0x01E1375C, cờ cỡ hạt
  0x01D15CD8 (gốc luôn 0), bảng độ mạnh 0x01D0D674 (bảng X-T4 khi LARGE), byte cỡ hạt 0x01D0D8E4 — tương ứng
  X-T3 0x1E884AC / 0x1D87BC8 / 0x1D7F600 / 0x1D7F870 trong xt3-cfw. Sao chép C1–C7: 0x00FF23CC.
- `ext/xt3_build.py` (xt3-cfw, giấy phép MIT `ext/LICENSE-xt3-cfw.txt`): đọc bảng hạt lớn từ FWUP0024.DAT.
- `verify_v211.py`: như v2.10 + kiểm tra GRAIN SIZE (menu, lưu, sao chép, dirty, recipe, 4 chỗ máy chạy thật).

# v2.10 — v2.08c + CLARITY thay cho Smooth Skin (mã nguồn)

    python build_v210.py <thư mục v2.02> <FUJIMOD/RECIPES> <thư mục ra> [<repo>]

- `clarity/clarity.c`: bộ lọc CLARITY (Thumb, số nguyên, ~1,5 KB ngăn xếp). Mờ = B-spline bậc 3 qua trung bình
  các ô lưới 2^s điểm (~rộng/96), lấy mẫu mỗi 8 điểm; Y' = Y + k·m(B)·clamp(Y−B, −64, 63). `clarity/model.py` là
  mô hình khớp từng bit, `clarity/emu_test.py` so code với mô hình trong Unicorn.
- `xt30_clarity.py`: dùng lại thuộc tính 0x0689 của Smooth Skin v2.02 (lưu theo ô, sao chép C1–C7, dirty
  check, dòng I.Q./Cn), đổi tên thành CLARITY, danh sách +5…−5 (mã 0, 1–5 = +1…+5, 6–10 = −1…−5), nới 7 chỗ
  giới hạn "≤ 2" thành "≤ 10", convert đồng nhất 0…10, khả dụng theo SHARPNESS, móc JPEG gọi `clarity_pass`.
- `loader_v210/`: bộ nạp đọc `clarity` thay cho `smooth_skin`.
- `verify_v210.py`: như v2.08c + kiểm tra CLARITY (văn bản, danh sách, lưu theo ô, móc JPEG == mô hình).

# v2.08c — LOAD RECIPE trong I.Q. và trong EDIT/SAVE CUSTOM SETTING → Cn (mã nguồn)

    python build_v208.py <thư mục v2.02> <FUJIMOD/RECIPES> <thư mục ra> [<repo>]

- Dòng LOAD RECIPE (CID 0x12) ngay dưới SAVE CURRENT SETTINGS trong trang Cn (0x013318FC; bảng mới đặt
  vào vùng bảng I.Q. cũ 0x014AE69C..0x014AEBDC, chỉ descriptor I.Q. trỏ tới).
- Cờ RW 0x014D0008 = 1 khi chọn recipe, = 0 khi chọn NONE, khi mở trang (sự kiện 1, 0x01CCFB80) và khi đóng
  (veneer 0x00F21148). Sự kiện 0x5E (SAVE CHANGES? → OK): `bl COPY` tại 0x01CCF360 thành `blx copy_and_name`
  (`save/save_v208.c`): COPY gốc rồi, nếu cờ bật, đặt tên ô (0x364) và ghi lưu (0x00FA1F04). RESET (0x5D) không đụng.
- `verify_v208.py`: chạy các sự kiện mở/lưu/huỷ/đóng/RESET của firmware trong Unicorn.

# v2.04 — LOAD RECIPE từ thư mục RECIPES (mã nguồn)

Cần: Python 3, unicorn, keystone-engine, capstone, clang (≥15) + ld.lld + llvm-objcopy,
và `build_v201.py` của repo (fast-boot pack/unpack).

    python build_v204.py <thư mục v2.02> <FUJIMOD/RECIPES (recipe có sẵn)> <thư mục ra> [<repo>]
    python e2e_v204.py      # nạp thử thẻ ảo rồi chạy SET thật

- Firmware (`xt30_load_recipe_sd.py`): property 0x068A, text 0x106D..0x10AE, I.Q. CID 0x19B,
  64 ô tên + 64 bản ghi 16 byte tại RO 0x014AF030.., RW 0x014D1108/0x014D1109.
- Bộ nạp (`loader/recipe_loader.c`): Thumb-2, đặt tại 0xFFF11E60..0xFFF13000 trong ffinit.bin
  (vùng trống ngay trên stack 0xFFF11A60..0xFFF11E60), gọi thay `bl 0xFFF13028` ở 0xFFF142EC
  (sau khi ffboot.bin đã đọc xong và checksum đúng). Chỉ dùng open/read/close của ROM qua bảng
  0xFFF14780. Không ghi thẻ, không ghi flash.
