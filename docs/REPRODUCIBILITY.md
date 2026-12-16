# 构建流程与复现检查

公开生成器在 Windows x64 上用用户准备的四份官方 `.DAT` 重建快速日用版，自动取得固定依赖，并校验每项输入及两份输出。按[生成教程](BUILD.md)操作。

## 普通读者现在可以复现什么

1. 按[下载步骤](DOWNLOAD.md)从富士官网取四份对应版本的 `.DAT`，放在同一个文件夹里。
2. [下载并解压公开版](https://github.com/greent0r/xt30-sd-lab/releases/latest/download/xt30-sd-lab.zip)，打开 `tools/check-files.html`，一次选中四份文件并点 **校验 SHA-256**。校验通过应显示“四份官方输入全部匹配”。
3. 按[生成教程](BUILD.md)运行 `Generate-XT30.cmd`，选择装有上述四份文件的目录。两份 `.bin` 完成后可独立用浏览器校验，再按[上机说明](USAGE.md)核对机身、启动和测试。

## 四份官方输入的校验指纹

按[官方下载指南](DOWNLOAD.md)准备以下四份 `.DAT`。其他机型的文件只作参考输入。

| 文件 | 用途 | SHA-256 |
| --- | --- | --- |
| X-T30 2.01 `FWUP0020.DAT` | 目标 SD 启动基线 | `68388ed62e4900955d0b617b90396262f01c32e3ea08ff1412025ae285435914` |
| X-T3 5.11 `FWUP0019.DAT` | X-T3 恢复基线和 R10 参考 | `9f2c75fd8a16a1d71b9218f6dbd3144b1f11820bcecd3a9608c8cda9f25f95a3` |
| X-T4 2.12 `FWUP0024.DAT` | 色彩与白平衡曲线 | `853d273b5603d3a2b93493f0ebd6a762b0b4b6bdc70317777775ae5f8ed93bc5` |
| X-T30 III 1.10 `FWUP0037.DAT` | 部分胶片色彩、文字及图标 | `8a32087606b1ded920458042528054b3b0416fbb04873e6840cfde031abd0d79` |

另有一份只用于交叉验证的 X-T30 II 2.04 `FWUP0029.DAT`，大小 50087164 字节，SHA-256 为 `723220a2c3781fa10585b1ed173a4df89aefe6208880f96fca97527bf398862c`。

## 维护者如何重建本地日用版

| 顺序 | 输入与操作 | 已验证的产物 |
| --- | --- | --- |
| 1. 准备 SD 基线 | 程序从 FujiMod 上游取得固定版本的运行组件，在电脑上用 X-T30 2.01 与 X-T3 5.11 的官方 `.DAT` 生成两套恢复基线。 | 两套基线与维护机已验证的文件逐字节一致。 |
| 2. 生成 FX 蓝参考 | 使用 X-T3 恢复镜像、X-T4 2.12 输入与固定的 `xt3-cfw` 配方。 | 重建后的 FX 蓝参考与维护机缓存逐字节一致。 |
| 3. 生成白平衡参考 | 从上游取得固定 R10 参考脚本与差分，用 X-T3 5.11 的官方 `.DAT` 在电脑上构建并核对完整参考镜像。 | 重建的 R10 参考与现有输入逐字节一致。参考依赖详见权利及来源说明。 |
| 4. 重建胶片、FX 蓝和白平衡 | 在目标基线上按顺序接入三个阶段。X-T4 提供色彩及白平衡数据，X-T30 III 提供部分色彩及资源。 | 在空输出目录重建了胶片基线和 FX 蓝中间件，然后生成了两种日用产物。 |
| 5. 核对快速加载和输出 | 从同一个标准构建得到快速版，校验空段还原、文件结构、配对规则和确定的摘要。 | 快速日用版 `ffboot.bin` 和 `ffinit.bin` 与原有日用版逐字节一致。 |

[FujiMod 恢复页面](https://fujimod.com/recovery/) · [固定参考的来源及许可](../THIRD_PARTY_NOTICES.md) · [功能与测试结果](STATUS.md)

运行环境为 Windows x64、Python 3.11、Capstone 5.0.9、Keystone Engine 0.9.2、Unicorn 2.1.4。Lato Bold 用于构建阶段的参考图标。公开工具使用程序生成的 RAF 测试头，开发中的照片另用于实拍验证。

### 基线和参考文件的校验指纹

| 构建输入 | SHA-256 |
| --- | --- |
| X-T30 恢复基线 `ffboot.bin` | `f9a3aa3d669182afa2366397e316cc7ea58340706509ebf706611c0c7ccadfb7` |
| X-T30 恢复基线 `ffinit.bin` | `40afeb6b26e934faeb679078518ae07ce859c973ecc81c04649bfff2f0eb8522` |
| X-T3 恢复基线 `ffboot.bin` | `f6663ddab658b9bcdff2cb43e91697e475965ed2682fe4571bab2ac3d4ed57df` |
| X-T3 恢复基线 `ffinit.bin` | `c51adc5290e776a38112e2549ff6c6928883d8557a223f210bcf48e75d4a0808` |
| 完整 FX 蓝参考镜像 | `8c4c5b931d3ccef1dd71f44bb38c2691b1e7bb502465d1ddfff2830903875b90` |
| 完整 R10 参考镜像 | `403fc297bf40321fe2381e080382c03a63941ecaa5714d0f048e15e5441db4d2` |

### 公开工具的当前限制

- 用户手动准备四份官方 `.DAT`。恢复文件和参考镜像由工具在临时目录构建，无需单独下载或解包。
- 首发目标为 Windows x64。macOS、Linux 和 Windows ARM 没有发布包。联网用于取得固定摘要的依赖。
- 工具输出电脑目录里的快速 SD 启动两件套。上机、实拍和恢复按[使用说明](USAGE.md)操作。 [详细发布声明](DISTRIBUTION.md)

## 已知启动文件的校验指纹

按构建名称配对。SHA-256 匹配说明文件内容一致，机身和存储卡的兼容性仍需实测。

| 构建 | 文件 | 字节 | SHA-256 |
| --- | --- | ---: | --- |
| 快速日用版 | `ffboot.bin` | 29716480 | `562a73fea51e1da7045bf6f9f728cd7bebb8decb94793dfd08ad5eaee751ab9f` |
| 快速日用版 | `ffinit.bin` | 40808 | `dfcfa28f6248f8b616a38ca786d0342c93a5b3094510f00987fdcfa346a0994b` |
| 标准日用版 | `ffboot.bin` | 63664128 | `3b5b42f71148d1fb01baf6a808daa02cb06e96a143a8914da49547bf798f25e2` |
| 标准日用版 | `ffinit.bin` | 40808 | `0a8823e4e2e2ce9f9f75d46b0f96fc254caaea30170cb0ca7d85b20b03c4250d` |

## 命令行校验

在文件所在目录，按要检查的文件名执行下列命令。示例检查四份官方输入；检查启动包时把文件名换成 `ffboot.bin` 和 `ffinit.bin`。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\FWUP0020.DAT,.\FWUP0019.DAT,.\FWUP0024.DAT,.\FWUP0037.DAT
```

macOS 可用 `shasum -a 256 FWUP*.DAT`，Linux 可用 `sha256sum FWUP*.DAT`。
