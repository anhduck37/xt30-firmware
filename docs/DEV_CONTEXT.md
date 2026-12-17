# Fujifilm X-T30 (v1) SD-Boot Mod — Developer Context & Handoff (After `v2.02`)

Tài liệu tổng hợp toàn bộ ngữ cảnh kỹ thuật, giới hạn an toàn, bản đồ bộ nhớ đã cấp phát và lộ trình kế tiếp để có thể mở phiên làm việc mới phát triển tiếp `v2.03+` mà không cần quét lại từ đầu.

---

## 1. Mục tiêu, Môi trường & Hàng rào an toàn
- **Thiết bị:** Fujifilm **X-T30 đời 1** (X-Trans IV, X-Processor 4, FW gốc `2.01`).
- **Workspace:** `C:\Users\Admin\OneDrive\Desktop\ModFirmware` (Windows PowerShell 5.1).
- **Python & Emulator:** Luôn chạy bằng `.\.dev-tools\python\python.exe` (đã cài `unicorn`, `capstone`, `keystone` trong `.dev-tools\site-packages`).
- **Hàng rào an toàn BẮT BUỘC:**
  1. **CHỈ SD-BOOT:** Chỉ xuất `ffboot.bin` + `ffinit.bin` nạp RAM từ thẻ SD FAT32. Tuyệt đối không ghi NAND/ROM/Flash/EEPROM hay tạo `.DAT` flasher. Giữ NVRAM Stock-Safe.
  2. **KHÔNG ĐOÁN MÒ OFFSET:** Mọi địa chỉ, lệnh gốc và offset struct phải xác minh trực tiếp từ `XT30-SD` / `XT30-SD-v2.02` hoặc `fujimod-main`.
  3. **TEST UNICORN TRƯỚC KHI LÊN MÁY THẬT:** Luôn chạy full Unicorn test + strict diff + kiểm tra ARM fast-loader checksum trước khi xuất bản.
- **Giới hạn đã xác nhận:**
  - Không mở khóa **Clarity** (thiếu hardware opcodes và trần RAM 216 MiB trên X-T30).
  - X-T30 FW 2.01 không có DSP Smooth Skin phần cứng (`recbfSmoothingProcess` `0x3A` là Motion Panorama seam smoothing; `UI_SETP_BEAUTIFULSKIN` `0x382` là OSD chết).

---

## 2. Trạng thái các phiên bản đã kiểm chứng thực tế trên máy thật

| Phiên bản | Thư mục build | Script build | Tính năng tích lũy | SHA-256 `ffboot.bin` |
|---|---|---|---|---|
| `v0.0` (Base) | `XT30-SD\` | `Generate-XT30.cmd` | `xt30-sd-lab` gốc (Classic Neg, Eterna BB, Nostalgic Neg, Reala Ace, FX Blue I.Q./Q, AWB Priority) | Pinned baseline |
| `v1.0` | `XT30-SD-Nhom1\` | `build_nhom1.py` | Lưu `WB Shift (R/B)` (14 WB modes) & `FX Blue` theo `C1–C7`, lưới 2D WB Shift trong Edit/Save, Dirty Check, fix gạt trái FX Blue | `d91125545194bb81...` |
| `v2.01` | `XT30-SD-v2.01\` | `build_v201.py` | `v1.0` + Highlight/Shadow `0.5`-step (`-2.0..+4.0`, 13 mức), 6 icon Q Menu GVFF (`0x0D2F..0x0D34`), ISP 40-pt curve, RAW Dev, EXIF x10 | `9157650e2a6f50f6...` |
| **`v2.02` (Mới nhất)** | **`XT30-SD-v2.02\`** | **`build_v202.py`** | **`v2.01` + Smooth Skin Effect (`OFF/WEAK/STRONG`) pure-ARMv7 integer bilateral YUV422, I.Q. & Edit/Save `C1–C7`, Stock-Safe** | **`0b0b20ef48b507e4...`** |

- Checksum đầy đủ `v2.02`:
  - `ffboot.bin` (`29,716,480` B): `0b0b20ef48b507e41b8fa0ce2a771c2a502535ff67b329836d24c99f571e3d53`
  - `ffinit.bin` (`40,808` B): `49bf184f80318d474a06a7fd2586858d9dbc4527ded7420bf87f3ae8047585d6`
  - Fast-loader ARM checksum: `0x4769a184`
- Lệnh rebuild & kiểm thử `v2.02`:
  ```powershell
  Set-Location 'C:\Users\Admin\OneDrive\Desktop\ModFirmware'
  .\.dev-tools\python\python.exe build_v202.py
  ```

---

## 3. Quy tắc vàng Kernel RTOS X-T30 (BẮT BUỘC NHỚ!)
- **CẤM DÙNG VFP/NEON TRÊN NON-VFP TASK:**
  - Bộ chuyển ngữ cảnh kernel (`0x00058AE4..0x00058B00`) kiểm tra `[TCB + 0xA0]`; nếu bằng `0` thì ghi **`FPEXC = 0`** (tắt VFP/NEON). IRQ handler (`0x00058704`) chỉ lưu `d0..d15` (không lưu `d16..d31`).
  - Task `recbfCompress` (`0x01E551DC` -> `0x01E553EC`) chạy với `[TCB + 0xA0] == 0`. Bất kỳ lệnh VFP/NEON nào sẽ gây treo cứng (Undefined Instruction trap).
  - Mọi hook trên task chụp/nén ảnh phải dùng **pure ARMv7 integer (`r0..r12`)** và test Unicorn với **`FPEXC = 0`**.
- **Hợp đồng `UniJpeg` (`0x01E553EC -> bl 0x01DFE79C`):**
  - Điểm gọi duy nhất của `UniJpeg` trong `0x01D00000..0x02100000` (phủ cả chụp JPEG lẫn RAW Conversion).
  - `r1 = cfg`: `cfg[0] == 0` là Main JPEG (packed `Y0 Y1 Cb Cr` 4:2:2 unsigned `0..255`, neutral `128`); `1` là thumbnail; `2` là planar preview.
  - `r2 = yuv_desc`: `[+0x04]` addr (`< 0x80000000`), `[+0x0C]` stride_bytes, `[+0x10]` width_bytes (`width_px << 1`), `[+0x14]` height.
  - D-Cache API: `0x00058C3C(addr, len)` = Clean & Invalidate, `0x00058C44(addr, len)` = Clean (yêu cầu `addr != 0`, `len != 0`, `addr + len < 0x80000000`).

---

## 4. Bản đồ tài nguyên đã cấp phát sau `v2.02` (Cho `v2.03+`)

| Tài nguyên | Đã sử dụng tới `v2.02` | Mốc trống tiếp theo |
|---|---|---|
| **Custom Properties** | `0x0684` (FX Blue), `0x0685..0x0688` (AWB shifts), `0x0689` (Smooth Skin). `MENU_CACHE_BOUNDS` = `0x0689` | **`0x068A`** |
| **Text IDs** | `0x105B..0x1062` (films), `0x1063` (FX Blue), `0x1064..0x1065` (AWB), `0x1066..0x106B` (0.5-step tone), `0x106C` (Smooth Skin). `TEXT_GATES` & 21 `TEXT_LIMITS` = `0x106C` | **`0x106D`** |
| **I.Q. Menu `prop=9` CIDs** | `0x146` (FX Blue), `0x199` (FX Blue Q), `0x19A` (Smooth Skin) | **`0x19B`** |
| **EditCustom `prop=0x2F` CIDs** | `0x00..0x0F` (gốc), `0x10` (FX Blue), `0x11` (Smooth Skin) | **`0x12`** |
| **Custom Slot 256B Extensions** (`0x017BFCB0 + 0x7BE4 + bank*0x83D0 + domain*0x100`; Live `-0x1C0`) | `+0x90..+0x97` AWB, `+0x98..+0x9F` WB Shift (`"WBR1"`), `+0xA0..+0xA7` Tone 0.5 (`"THS1"`), `+0xA8..+0xAF` Smooth Skin (`"SSK1"`) | **`+0xB0..+0xB7`** (`0x017C7944`, Live `0x017C7784` — cần kiểm tra 0 refs trước khi dùng) |
| **RW Arena (`0x014D1100..0x014D2000`)** | `0x014D1100` (FX Blue), `0x014D1104` (Smooth Skin), `0x014D1110` (AWB prio), `0x014D1114` (AWB len) | `0x014D1108..0x014D110F` (8B) và các vùng trống trên `0x014D1200` |
| **RO/DATA (`0x014AC000..0x014B2000`)** | `v2.01`: `0x014AC000..0x014AE424`; `v2.02`: `0x014AE440..0x014AF024` | **`0x014AF030..0x014B2000` (~12,240 B liên tục)** |
| **RX Arena (`ARENAS[0]` `0x014B2000..0x014BC000`)** | `v2.02` dùng 7 vùng (~2,080 B) | **~2.2 KB tổng hợp** trong 11 khe trống: `0x014B5EA0` (352B), `0x014B4000` (256B), `0x014B5D10` (240B), `0x014B9C90` (208B), `0x014BA800` (200B), `0x014B5B40` (192B), `0x014B2F50` (176B), `0x014B2750` (176B), `0x014B4F90` (160B), `0x014B5C60` (160B), `0x014B6670` (144B) |

---

## 5. Lộ trình gợi ý cho `v2.03+` (Ưu tiên làm từng tính năng nhỏ)
1. **HUD hiển thị nhanh trên Live View:** Vẽ tên slot (`C1–C7`) và mức `WB Shift (R/B)` hiện tại.
2. **`RECIPE IN EXIF` + Kho Recipe trên thẻ SD (`SD Recipe Loader`):** Ghi tên Recipe vào EXIF ảnh JPEG và nạp bộ Recipe JSON từ thẻ SD vượt giới hạn 7 slot.
3. **`Unlocked Controls`:** Gán lại nút quay phim (chấm đỏ) hoặc cần gạt `AUTO` để bật/tắt nhanh Flash (Godox TT350F) hoặc mở nhanh menu Recipe.
4. **`DATE FOLDERS`:** Tự động gom ảnh theo thư mục ngày trên thẻ SD.
5. **Khung ngắm & bố cục:** Lưới Golden Ratio / Spiral, khung `65:24 XPan` + `SURROUND VIEW`.
