# 下载四份富士官方固件

在电脑上新建一个文件夹，例如 `下载\XT30 官方固件`，把下表四份 `.DAT` 都存进去。合计约 262 MB。这一步在电脑上完成。

| 准备哪份 | 下载后应看到的文件名 | 大小 |
| --- | --- | ---: |
| [第一代 X-T30 · 2.01](https://www.fujifilm-x.com/zh-cn/support/download/firmware/cameras/x-t30/) | `FWUP0020.DAT` | 50,119,956 字节 |
| [X-T3 · 5.11](https://www.fujifilm-x.com/zh-cn/support/download/firmware/cameras/x-t3/) | `FWUP0019.DAT` | 50,136,252 字节 |
| [X-T4 · 2.12](https://www.fujifilm-x.com/zh-cn/support/download/firmware/cameras/x-t4/) | `FWUP0024.DAT` | 51,278,280 字节 |
| [X-T30 III · 1.10](https://www.fujifilm-x.com/zh-cn/support/download/firmware/cameras/x-t30-iii/) | `FWUP0037.DAT` | 110,561,516 字节 |

## 每个页面怎么点

1. 点击表格里的机型进入富士中国官网，核对顶部的 **Version / 版本**。比如第一份应显示 **X-T30、2.01**。
2. 在 Windows 按 **Ctrl + F**，Mac 按 **⌘ + F**，输入表中的完整文件名，例如 `FWUP0020.DAT`，跳到页面下方的 **Download** 区域。
3. 阅读该机型的下载许可。接受条款后选择 **I agree – Begin download**。如果页面随后显示单独的 **Download** 下载链接，再点击它。
4. 等下载完成，把文件放进刚才的文件夹，再处理下一份。浏览器若没弹出保存位置，打开浏览器菜单里的 **下载**，在文件旁选 **在文件夹中显示**。如果文件名多了 `(1)`，先核对是不是刚从官网下的这一份，再移进空文件夹并恢复表里的原名。

如果官网显示了不同的版本，或下载记录里找不到对应文件，先停在这一步。改文件名不会改变固件版本。版本和完整 SHA-256 指纹以[复现记录](REPRODUCIBILITY.md#四份官方输入的校验指纹)为准。

## 下完怎么确认

1. [下载指南和校验器 ZIP](https://github.com/greent0r/xt30-sd-lab/releases/latest/download/xt30-sd-lab.zip)，解压后双击 `tools/check-files.html`，用浏览器打开。
2. 一次选中四份 `.DAT`，点 **校验 SHA-256**。看到“四份官方输入全部匹配”就说明文件准备好了。也可以先下载一份、核对一份。校验在本机完成。

这四份文件是研究输入。对于第一代 **X-T30**，只有 `FWUP0020.DAT` 对应该机身的原厂升级。要生成实验用启动文件，请继续[生成教程](BUILD.md)。 [SD 启动说明](USAGE.md)
