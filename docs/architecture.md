# UV-K10 Pro 固件工程架构
2026-12-10 · 第一阶段。目标是保留 UV-K1 上 F4HWN Fusion v7.0.0 的交互、应用接口与开发方式，让板级实现、资源布局和恢复路径适配 K10 Pro。K1 是对照机，原厂 K10 Pro 是硬件与校准基线。

## 版本与证据

| 来源 | 固定版本与用途 |
|---|---|
| [F4HWN v7.0.0](https://github.com/armel/uv-k1-k5v3-firmware-custom/releases/tag/v7.0.0) | f6f34cbc3e10dd688f8348cc7f4300a859064621，Fusion 的 UI、App ABI、资源与对照构建 |
| [f0c 固件](https://github.com/f0c/uv-k10-pro-firmware-custom/tree/f59b10e779f6aad19c3cb7d667d45f738c432c0c) | f59b10e，GitHub compare 给出同一 merge base，领先该标签 25 个提交，落后 0。直接继承此树，避免再叠一次 K1 改动 |
| [f0c 网页](https://github.com/f0c/uv-k10-pro-flasher/tree/778c9f0d3828f34f0ffffb2656db80fefff1e49d) | 778c9f0，核对正常态、DFU、校准读取、镜像封装，参考协议。该快照根目录未见 LICENSE，发布端自行实现或另获授权 |
| [f0c iOS](https://github.com/f0c/uvk10ble/tree/30c2d0c67c5b4c6960b32dc33966af5d295af7ed) | 30c2d0c，K10Memory.swift、RadioStoreBackup.swift 的原厂数据模型、BLE 只读窗口。BLE 为辅助交叉检查 |
| [泉盛产品下载页](https://en.qsfj.com/support/downloads/11145) | 产品 11145 的英文固件条目 11434，中文条目 11411。已从官网所指下载源取得英文 8.02.16，分析见下；中文版以社区样本列证 |
| [guanzi008 研究](https://github.com/guanzi008/uv-k10pro-firmware/tree/f9d2cbc70482068548d977eb9c51abfb2cbeb6cc/docs) | f9d2cbc，包含板主报告、整片 SWD 样本分析、串口读回、原程序指令回放、CPS 布局。下文按证据种类区分 |
| [Kern 板级源码](https://github.com/qshosfw/kern/blob/97e536507cc538f265790833b89d82d61daa977f/src/board/uv-k1/src/pins/k10_pro.rs) · [IJV 作者安装记录](https://www.ijvradio.com/manual/v6/en/inizio.html) | 前者为独立实现，后者为另一套模块固件作者的安装经验。两者的刷机工具和数据布局均有各自的适用范围 |
| [Dondji](https://github.com/claychow/Dondji/tree/c80bea0ec52303c565070922a9db85bac2e8e5d1) | c80bea0，基于较早的 5.3.1；参考字体、拼音和信道名，不将整棵 UI 或旧版分区合入 v7 |

源码定义能证明程序会怎样访问地址；社区的读回仅证明其样机；本项目的英文固件文件值为本地计算。尚无本项目目标机的容量、分区内容或运行测量。

## 板上连线

| 功能 | K10 Pro 的连线与迁移含义 | 依据 |
|---|---|---|
| MCU、时钟、电源 | PY32F071 系列，社区 SWD 样本为 PY32F071C1BT6。f0c 配置 16 MHz HSE ×3；PB7 检测电源开关，高为开。软关机须处理 STOP、重新上电与 DFU | Core/CMakeLists.txt、App/board.c、社区 BL 样本 |
| 外置 NOR | SPI2，PA0 SCK、PA1 MOSI、PA2 MISO、PA3 CS#；256 B 编程页、4 KiB 擦除扇区。f0c 软件管理 2 MiB，另有板主确认 25Q32 密度 4 MiB | guanzi008 pinmap.md、f0c py25q16 驱动 |
| LCD、照明 | SPI1 PA5 SCK、PA7 MOSI、PB2 CS、PF2 D/C，ST7565 类显示驱动；RGB 分别 PB6、PA15、PB5，PA13 为键盘灯，跟随背光计时。固件复用 RGB 输出显示收发状态，顶灯接线需实机确认。K1 上 PA6 的 LCD 用法不能照搬 | 两个板级实现；原厂应用回放 |
| 键与音频 | PF8/PB4/PB3/PA14 逐线驱动，PB15/PB14/PB13/PB12/PA8 采样；PC13 独立 PTT，PA6 扬声器功放。PA13/PA14 与 SWD 脚复用 | board.c、keyboard.c；Kern |
| 射频 | BK4829，PF5 时钟、PF6 双向数据、PF9 片选。BK GPIO 控制射频通路；PB1/ADC_IN9 为分组音频采样，PB0/IN8 为电池测量 | guanzi008 pinmap.md、f0c 板驱动；天线与功率需仪表实测 |
| 广播与短波 | PB8 SCL、PB9 SDA 软件 I²C；代码有 BK1080 与 Si4732 两路径，后者地址 0x11、SSB 依赖外置补丁。两芯片是否同机装配、天线接口与切换按板型验收 | f0c si4732.c / bk1080.c、社区硬件记录 |
| GNSS、外接写频线 | USART1 PA9/PA10；f0c 让 GNSS 用 9600，关 GNSS 后还给 38400 写频口，BK4829 GPIO6 控电。K 口和 GNSS 有资源冲突 | App/app/k10_gps.c；插座触点未在本机测量 |
| BLE、USB | BLE 模块经 USART3 PB10 TX/PB11 RX，GPIO5 控电，社区报告 PHY6235SC。USB-C 原生 CDC 独立于此 UART，原厂描述符 36B7:0001（PA11/PA12 D−/D+）。用机身 USB 数据线做第一条非拆机链路 | k10_ble.c、社区 USB 描述符及板级源码 |

## 地址图

所有区间均为半开区间，左端包含、右端不包含。片内栏是 CPU 地址，片外栏是从 SPI NOR 第一个字节起算的物理偏移。

| 片内区间 | 容量 | 归属与恢复边界 |
|---|---:|---|
| 0x08000000–0x08002000 | 8 KiB | 驻留原厂 BL。社区中文版 BL 8.01.10 的最后一页 0x08001F00 开头有 104 B 设备相关数据。常规升级包只含应用，普通串口没有已验证的该区域导出路径 |
| 0x08002000–0x08020000 | 120 KiB | K10 应用、向量表、代码与常量。K1 Fusion 链接起点为 0x08002800，保留 10 KiB BL、应用 118 KiB |
| 0x20000000–0x20004000 | 16 KiB | 易失 SRAM；F4HWN overlay 目标装载地址 0x20000280，借用 4 KiB 扇区缓存。切换 app 时须核对 VMA、大小与 ABI |

英文官网包 118,974 B，SHA-256 为 `aa33d01a06c5f013ef46afb6c6a37dd16b15318d0e6409bbadfaba53bdb5ad5b`。本地复算 CRC16/XMODEM 为 0xC486，解包版本 8.02.16。应用 118,956 B，MSP 0x20003E20，复位向量 0x080020D5，结束于 0x0801F0AC，SHA-256 为 `061759672cc69a1b00420ce6fae67b0756d3db111f8fa4329cadc940dcd17f17`，与独立研究的应用哈希一致。中文版 8.01.49 社区样本应用 120,812 B、MSP 0x20003F20、结束于 0x0801F7EC。相同复位向量不能用于判别语种或机型。CPU 系统存储、UID、option bytes 及蓝牙模块自身 NVM 均在这两个应用镜像之外。[中文/英文样本记录](https://github.com/guanzi008/uv-k10pro-firmware/blob/f9d2cbc70482068548d977eb9c51abfb2cbeb6cc/docs/v7-research/firmware-language.md)

| 片外物理区间或基址 | 原厂用途与证据 | f0c K10 所用布局 |
|---|---|---|
| 0x000000–0x010000 | 原厂普通信道 64 B/条。K8/CPS 为 999 条，BLE 工具给出的 1024 是可容纳记录数。保留尾部共享扇区 | 保留原厂；自定义信道放配置 bank |
| 0x010000–0x020000 | 0x010000 为 14 个 VFO 记录，0x011000 属性，0x013000 设置，0x015000 A/B 状态，0x016000 扫描表，0x01A000 联系人，0x01E000 APRS 配置 | 保留原厂 |
| 0x020000–0x021000 | 单机校准。7 组静噪参数起于 +0，功率等从 +0xA8 开始，电池 ADC 表在 +0x118 | 必读物理原件；settings.c 按字段生成 0x0D0000 处的 F4HWN 镜像，含派生值，不能反向整块覆盖 |
| 0x021000–0x030000 | 含 0x022000 起 APRS 日志，其余未全解 | 保留原厂，包括未知字节 |
| 0x030000–0x050000 | 至少有原厂开机图 0x045000 起 1,032 B | 上游槽 0。备份函数实际擦 0x030000–0x04F000，覆盖图所在扇区；本项目首版停用多启动 |
| 0x050000–0x0B0000 | 字库/资源；ASCII 0x056300/0x056600，GB2312 0x056C00，SSB 补丁 0x0A0000–0x0A3DD8；与数字、图标相邻 | 保留，独立备份该整个范围 |
| 0x0B0000–0x100000 | 社区一个原厂样本呈 FF；逐机验空 | 以 64 KiB 为单位依次 bank 1、bank 0、共享校准镜像/标志/日志、K10 状态、bank 2 |
| 0x100000–0x102000 | 原厂样本空白不能证明所有机器空白 | 多启动 A/B 各一扇区 |
| 0x102000–0x182000 | 同上 | 多启动槽 1–4，每槽 128 KiB |
| 0x182000–0x1A2000 | 同上 | 配置 bank 3、4，各 64 KiB |
| 0x1A2000–0x1FE000 | 同上 | 46 个 8 KiB App 槽；前半为头、配置和资源，后半为代码。可选 FW_ASSETS 常量 0x1CA000 起与此范围相交，K10 默认关闭，规划新布局前维持关闭 |
| 0x1FE000–0x1FF000 | 可读窗口最后一扇区 | 保留，尚未分配 |
| 0x1FF000–0x200000 | 社区复现原厂启动从此取 104 B，实际语义待定。与 BL 末页的 104 B 分属不同芯片 | 保留，该范围在常规 CPS 整块读窗口之外 |
| 0x200000–0x400000 | 若本机为 25Q32，这 2 MiB 的用途、内容及非拆机首次读取能力待定 | 超出 f0c 2 MiB 管理范围，不分配 |

普通串口已发表的连续读回范围为 [0, 0x1FF000)，即 2,093,056 B。以 2 MiB 计算差 4,096 B；以 4 MiB 计算差 2,101,248 B。建议分别登记容量证据、协议窗口和实得字节数。社区报告 25Q32 后缀及厂商未定，本机应以 JEDEC/板型证据更新。[独立 NOR 读回](https://github.com/guanzi008/uv-k10pro-firmware/blob/f9d2cbc70482068548d977eb9c51abfb2cbeb6cc/docs/v7-research/nor-and-fonts.md) · [f0c 存储驱动](https://github.com/f0c/uv-k10-pro-firmware-custom/blob/f59b10e779f6aad19c3cb7d667d45f738c432c0c/App/driver/py25q16.c)

## 软件与交付边界

1. **固件仓库**保留 Core 启动/链接、Drivers 与板级条件、App/driver、App/app（按键事件、无线电状态机、调度）、App/ui（F4HWN 页面与菜单）、App/apps（可装载应用）和构建说明。K1 以不可变 tag 对照；板型差异收在 K10 分支和 preset。首版保持 UI 语义，物理键通过 K10 映射验证。配置翻译在 schema 层完成。
2. **汉化**先抽菜单和状态字符串，以字符串 ID 驱动中英资源，对词表生成最小字集；第二阶段加入中文信道名与输入法。定义存储编码、字节长度、截断和旧配置迁移。用 manifest 绑定字体版本、偏移、长度、CRC 与固件 build ID；验证缺字、双守同行截断、多页菜单、回退语言、掉电保存。Dondji 的旧字库地址和第三方 K10 字库地址均需重新分配。
3. **变体**建议 Core（主界面、基础收发、写频），Field（Core + GNSS/频谱），Full（经验证的扩展 App）。板上无 Si4732 则屏蔽 SW Radio；语言、板型、App API 和资源版本参与构建标识。可装载 App 优先按选择打包，只有影响常驻代码的开关才重新链接；每次检查每槽空间、累计槽数和链接预算。
4. **在线选配**参考 OpenWrt Firmware Selector 与 ASU 的请求/作业/制品分层。公开固件源码与本地构建方法，提供网页勾选和浏览器本地 Web Serial 刷写。私有服务接收白名单 feature ID 与固定 target/revision，规范化配置，按源码、工具链、语言、资源、manifest 摘要缓存；队列去重，隔离 worker 构建，限额限时。返回进度、错误或有期限的下载链接，附机型、语言、功能、哈希、签名和版本。浏览器仅下载产物，在本机校验并选串口。设备备份停留在用户端。[OpenWrt Firmware Selector](https://github.com/openwrt/firmware-selector-openwrt-org) · [ASU](https://github.com/openwrt/asu)
5. **发布**固件 repo 公开时保留上游 LICENSE、NOTICE 及依赖声明。静态刷机前端可交付部署，浏览器收到的脚本天然可查看；编译/打包服务实现、下载授权后端、worker、存储凭据和签名私钥在独立私有仓库与运行环境。原厂包、校准、设备标识和研究用镜像保存在本地。发布前从干净检出重建，抽检 Git 历史、制品清单与下载权限，完成至少一台匹配版本的回退演练。

## 本项目第一阶段的选择

用户确认样机带 GPS 和短波，使用官网当前提供的固件作为分析与恢复输入。单镜像 K10 首版保留逻辑地址到 0x0C0000/0x0D0000 的映射、K10 状态区和 46 槽 App 布局；配置中禁用多启动及其热切换/恢复覆盖层。CMake 在 K10 重新选中多启动时拒绝构建，直至为槽 0 找到经本机备份确认且与其他区域互斥的地址。原厂配置客户端的物理写入与本项目 App 安装分属不同命令；本版保留前者的只读备份，App 安装继续使用专用槽协议。校准恢复后续优先在匹配的原厂环境中评估。SystemInfo 的 Flash 统计使用 K10 链接基址。
