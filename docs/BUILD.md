# 在 Windows 生成 X-T30 启动文件

适用于 **64 位 Windows** 和第一代 **X-T30 机身固件 2.01**。生成时只用电脑，相机和 SD 卡在最后一步才用到。[下载生成工具 ZIP](https://github.com/greent0r/xt30-sd-lab/releases/latest/download/xt30-sd-lab.zip)，解压到电脑。

## 1. 下载四份官方固件

按[官方下载指南](DOWNLOAD.md)准备 `FWUP0020.DAT`、`FWUP0019.DAT`、`FWUP0024.DAT`、`FWUP0037.DAT`。新建一个 `XT30 输入` 文件夹，把四份 `.DAT` 放进去并保留原名。生成工具解压到另一个文件夹。

工具会在下一步从上游取得固定依赖，并自动准备原来需要单独操作的恢复文件和参考材料。可先用[离线校验器](../tools/check-files.html)核对四份文件。使用前请阅读[项目声明](DISTRIBUTION.md)及[第三方来源](../THIRD_PARTY_NOTICES.md)。

## 2. 双击生成

1. 打开刚才解压的工具目录，双击 **`Generate-XT30.cmd`**。
2. 在弹窗里选中 `XT30 输入` 文件夹，点**确定**。黑色窗口会显示校验与生成进度。此时要联网以获取固定版本的依赖。电脑无需预装 Python 或 Node.js，固件计算在本机进行。建议预留约 1 GB 临时空间。
3. 显示“生成完成，两份文件均已校验”后，打开的 **`XT30-SD`** 文件夹中会有 `ffboot.bin` 和 `ffinit.bin`。重复生成时会创建 `XT30-SD-2` 等新文件夹。

## 3. 复制到测试卡

将结果中的**两份** `.bin` 一起复制到 SD 卡根目录。先备份卡和相机设置，再按[SD 启动和恢复说明](USAGE.md)操作。四份 `.DAT` 和生成工具保存在电脑。

## 如果窗口报错

- **官方文件缺少或 SHA-256 不匹配**。按指南核对原始文件名和版本。浏览器添加 `(1)` 时先确认文件正确，再改回原名。
- **参考文件不匹配**。工具自动核对恢复文件和参考数据。出现摘要不符时请保留错误提示并反馈。 [所需指纹](REPRODUCIBILITY.md#基线和参考文件的校验指纹)
- **第 2 步显示 HTTP 404**。错误信息会列出下载地址。v0.2.0 使用的 FujiMod 网页资源已经失效，请换用[最新工具 ZIP](https://github.com/greent0r/xt30-sd-lab/releases/latest/download/xt30-sd-lab.zip)，仍选原来存放四份 `.DAT` 的文件夹。
- **联网或下载失败**。检查能否访问 `python.org`、`nodejs.org`、`github.com`、`files.pythonhosted.org` 和 `raw.githubusercontent.com`。生成器从 [FujiMod 的固定版本发布页](https://github.com/justjake/fujimod/releases/tag/build-f93adfeb7ab4e24ffc11d347b0757436bdf5bf4b)取得恢复组件。只有完整两件套通过校验后，才会出现在结果文件夹。

已有 Windows x64 Python 3.11 时，也可执行 `py -3.11 generator/build.py --input-dir "C:\XT30 输入"`，将目录替换成自己的实际位置。
