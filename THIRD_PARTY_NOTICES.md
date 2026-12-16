# 第三方来源与致谢

这里列出运行时依赖、研究参考和各自的上游项目。发布包收录原创说明和工具源码。上游软件与输入由使用者获取，或由工具从相应上游按固定版本下载。第三方许可只覆盖各项目有权授权的材料。

| 参考来源 | 用途与许可 |
| --- | --- |
| `zzzx99/XT30-custom-firmware` | 一代 X-T30 的复现研究和验证路线。研究时的公开快照标注 CC BY 4.0，发布核对时原仓库已无法公开访问。 |
| [justjake/fujimod](https://github.com/justjake/fujimod) | SD 卡启动工具与恢复环境。生成器从[固定版本 Release](https://github.com/justjake/fujimod/releases/tag/build-f93adfeb7ab4e24ffc11d347b0757436bdf5bf4b)获取并校验上游 JavaScript 包。FujiMod 使用 GPLv2，生成器的发行 ZIP 只收录本项目源码。 |
| [johnborillo/xt3-cfw](https://github.com/johnborillo/xt3-cfw) | X-T3 胶片移植、文件校验与快速加载参考。上游仓库采用 MIT。 |
| [Yiliiiiiiii/fujifilm-xt3-r6-firmware](https://github.com/Yiliiiiiiii/fujifilm-xt3-r6-firmware) | X-T3 R10 白平衡参考。生成器直接从上游获取固定版本的脚本和差分，本项目发布包没有附带这些文件。检查的快照没有明确的仓库级开源许可，本项目的 MIT 不适用于它们。 |
| [富士胶片官方固件](https://www.fujifilm-x.com/zh-cn/support/download/firmware/cameras/x-t30/) | 实验比较所用的机身固件、图像处理资料和资源由权利人控制。本仓库的 MIT 不涵盖这些材料。 |
| [Python](https://www.python.org/downloads/release/python-3119/) | Windows 入口可从 Python 官网取经过固定摘要校验的解释器。适用 Python Software Foundation 许可。 |
| [Node.js](https://nodejs.org/en/download/archive/v24.11.1) | 工具从 Node.js 官网获取固定版本的 Windows 运行环境，以便在本地运行 FujiMod 的发布组件。适用上游包内的许可。 |
| [Capstone](https://pypi.org/project/capstone/5.0.9/)、[Keystone Engine](https://pypi.org/project/keystone-engine/0.9.2/)、[Unicorn](https://pypi.org/project/unicorn/2.1.4/) | ARM 解码、汇编及模拟。工具从 PyPI 下载固定版本，各自的许可文件随其上游软件包提供。 |
| Lato Bold | 从固定版本的 X-T3 CFW 上游取得字体与 SIL Open Font License。只供本地生成过程使用。 [上游许可](https://github.com/johnborillo/xt3-cfw/blob/1ac513674cdf533cf106d89f865aaf309bf04c20/fonts/OFL.txt) |

如果后续发布包含第三方代码的工具，需逐文件核对来源、许可和对应的义务。仅以外部链接参考开源项目，不会授予本项目重新发布其专有输入或生成物的权利。
