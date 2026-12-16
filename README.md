# Olafi · UV-K10 Pro

**[Olafi v1.2.6 在线升级](https://iittu.github.io/uvk10pro-Olafi-firmware/?v=126#flash)**　从 v1.2.5 升级只需刷主固件，请先备份配置和校准。内置 APRS 保留弱音频细节，收包时延后 GPS 配置命令。手动切换 A/B 后先守新通道，双守收听结束后约 100 ms 恢复轮询。隐藏菜单的「全部开放」「全部禁用」选中后按 MENU，看到「确认?」再按 MENU 保存，EXIT 取消。全局禁用保留各信道原有锁设置。请仅在获准的频率和条件下发射。

**[更新 Pager TX 1.2](https://iittu.github.io/uvk10pro-Olafi-firmware/?apps=pager_tx#apps)**　已运行 Olafi v1.2.5 或 v1.2.6 的手台正常开机，连接 USB，点击「仅安装所选 App」。原槽升级，无需卸载或重刷主固件。发中文给 ADVISOR 时选「BP机」。没有拼音候选字时按 `1` 切换为「K5」或「配对」。发给 BB Pager RX 请选择「配对」。

**[更新 BB Pager RX 1.1](https://iittu.github.io/uvk10pro-Olafi-firmware/?apps=pager_rx#apps)**　已运行 Olafi v1.2.5 或 v1.2.6 的手台正常开机，连接 USB，点击「仅安装所选 App」。保留原传呼号和铃声设置，无需卸载、重刷主固件或更新 Pager TX。收到 K5 的中文传呼后，若仍显示为英文或符号，按 `1` 切换当前消息的中英文显示。

**[安装收发两款 App](https://iittu.github.io/uvk10pro-Olafi-firmware/?apps=pager#apps)**　包含 Pager TX 1.2 和 BB Pager RX 1.1。旧版主固件请先备份配置和校准数据，再通过[工作台](https://iittu.github.io/uvk10pro-Olafi-firmware/)升级到 Olafi v1.2.6。 [按键及频率范围](docs/pager.md)

短按 PTT 预览并核对实际发射频率。若显示「有授权按MENU」，仅在已获授权时按 MENU，看到「按PTT单发」再按 PTT。预览 10 秒内有效，退出、超时或本次发送完成后需重新确认。

已通过 ARM 模拟收发、频段边界和模拟串口安装读回测试。尚未验证实机射频性能及第三方传呼机互通。

**v1.2.4 GPS 度分秒显示**　「定位蓝牙 → 位置」的菜单预览和定位页都显示度、分、秒与方向，秒保留两位小数。从 v1.2.3 升级只需在 [Studio](https://iittu.github.io/uvk10pro-Olafi-firmware/#flash) 更新主固件，字库和 App 无需重装。

[在线刷机](https://iittu.github.io/uvk10pro-Olafi-firmware/#flash) · [下载最新版](https://github.com/iittu/uvk10pro-Olafi-firmware/releases/latest) · [操作与构建手册](docs/olafi.md) · [版本记录](CHANGELOG.md)

Olafi 是为泉盛 **UV-K10 Pro（GPS + Si4732，中文 BL 8.01.10 或英文 BL 8.02.05）** 开发的中文固件。单守只显示当前信道，双守时上方固定为 A，按 A/B 交换上下两路。除了日常对讲，还可以在机上输入中文、收短信、发 APRS 信标、跟踪队友和卫星、查看频谱、收听 FM 和短波。用浏览器连接 USB-C 就能更新固件、备份校准和安装 App。

内置 APRS 收到位置后按 `MENU` 进入 GeoNav，按 `1` 查看最多 5 个台站的编号和呼号。新版已通过 ARM 回放，尚待实机验证。[首次安装和升级步骤](#安装与升级)

## 备份与还原

[打开 Studio 分项还原](https://iittu.github.io/uvk10pro-Olafi-firmware/#restore) · [操作说明](docs/olafi.md#备份与分项还原)

正式版 v1.2.1 起可双读备份配置，v1.2.3 新增 APRS 台站字段，共 71 项，按字段和信道范围比对、勾选与还原。安装字库时下载的原资源区 BIN 也可还原，请保留文件名。校准 BIN 仅比对。请保管好含信道、位置和呼号的本地文件。

## 单守主页

| 单守待机 | 接收中 |
| :---: | :---: |
| ![单守待机](docs/screenshots/single-idle.png) | ![单守接收](docs/screenshots/single-rx.png) |

单守截图来自 v1.2.1 ARM 回放。A/B 切换当前信道，扫描范围启用时下方留给起止频率。

## 双通道主页

| 中文信道名 | 双 VFO 与中继设置 |
| :---: | :---: |
| ![双信道主页，显示中文名称和频率](docs/screenshots/olafi-screen.png) | ![A 上差 5 MHz，B 下差 0.6 MHz，两路各自显示亚音](docs/screenshots/olafi-vfo-indicators.png) |
| 同一信道接收 · 438.80000 MHz | 按住 PTT 发射 · 438.20000 MHz |
| ![B 路应急中继接收，下方小字反白](docs/screenshots/olafi-name-rx.png) | ![发射时保留应急中继，反白显示下差 0.600 MHz 后的频率](docs/screenshots/olafi-name-tx.png) |
| VFO 接收信号与活跃频率 | VFO 发射功率档与麦克风电平 |
| ![接收时沿 B 路数字轮廓高亮，中央显示信号表](docs/screenshots/olafi-receive.png) | ![发射时分别显示功率档和 MIC 电平](docs/screenshots/olafi-transmit.png) |

> 双通道截图取自 v1.2.0 的 ARM 固件与 App 回放。128 × 64 点阵放大 3 倍展示，频率、呼号、坐标、信号、电压和短信均为测试数据。

- **读频率**　每行独立显示收发频差和亚音。同频时频差留空，`R` 是接收亚音，`T` 是发射亚音。`L / M / H` 表示功率档，`W / N` 表示宽带或窄带。发射条显示档位，实际瓦数需要测量。
- **PTT 模式**　`CL` 表示按住发射、松开接收。`OP` 表示按一次开始发射，再按一次结束。
- **守听模式**　状态栏的 MO 表示单守，只听当前主通道。长按 2 可开关双守，也可以进入「电台 → 收发模式」选择单守、双守应答、跨段或主发双守。切换后松开按键，重启会恢复设置。旧版没有保存的选择需要重选一次。
- **双守**　发射结束回到空闲接收后，约 100 毫秒轮询另一路。同段和跨段都适用。正在接收通话时会继续跟台。
- **三个侧键**　进入「按键」分别设置短按、长按。可选普通 PTT 或固定 B 通道的 B PTT，松开侧键恢复接收。

## 常用按键与应用

| 分类菜单 | 已装应用数量 |
| :---: | :---: |
| ![分类菜单可进入应用、定位蓝牙和全部选项](docs/screenshots/olafi-categories.png) | ![应用列表右侧显示当前安装数量](docs/screenshots/olafi-apps.png) |

主页默认「数字优先」。短按 `#` 后顶栏显示 **F**，执行一次快捷功能、再按 `#` 或等待 3 秒即取消。要恢复原键位，进入「菜单 → 按键 → 键盘模式」选「功能优先」，数字键直接执行功能，先按 `#` 再输入频率或信道号。重启保留选择，长按功能不变。

| 主页按键（数字优先） | 操作 |
| --- | --- |
| `A/B` · `V/M` · `BAND` | 交换上下信道（单守切换当前信道）、信道与频率模式、频段 |
| `←` · `→` | 上一个或下一个信道，频率模式按步进减或加 |
| `MENU` · `EXIT` | 进入分类或确认，逐级返回。「全部」保留原有菜单顺序 |
| 长按 2 | 开关双守，松键后记住设置 |
| `0–9` · 长按 `#` | 直接输入频率或信道号、锁键或解锁 |
| `# 0` · `# 1` · `# 2` · `# 3` | FM 广播、静噪、内置 APRS、解调模式 |
| `# 4` · `# 5` · `# 6` | 一键对频、亚音扫描、天气信道 |
| `# 7` · `# 8` · `# 9` | 发射功率、频谱、呼叫信道 |
| 长按 `6` | 打开已装应用，左右选择，按 `MENU` 运行 |

Studio 提供 **85 个 App（含 2 个传呼扩展），45 个通用安装槽**，也支持本地兼容的 FAP1 文件。可按需选装、查看和移除应用。展开「开机画面」可导入图片或设置两行中文开机文字。「应用数据」可管理 MDC1200 联系人和卫星数据。

**个人传呼机**　[Pager TX 和 BB Pager RX 安装与按键说明](docs/pager.md)。支持数字、英文、九键拼音、12 条中文短语和只响铃。收方保持 BB Pager RX 在前台，按 `0` 设号码。发方在 Pager TX 按 `MENU` 设相同号码，短按 `PTT` 预览，再按屏幕提示确认。请在获准使用的同频直通信道联测。

## 中文输入与短信

| 同码拼音与候选字 | 短信收件 |
| :---: | :---: |
| ![输入 7426 后同时展示六组拼音并高亮默认读音](docs/screenshots/olafi-ime-readings.png) | ![手台收到中文短信，内容为已到山顶，信号良好](docs/screenshots/olafi-sms.png) |

在「信道 → 命名信道」或「应用 → 短信」用 `2–9` 输入拼音。候选字随按键刷新，默认读音反白。按 `1` 直接取首字，或按 `MENU` 后左右切换读音，再用 `1–6` 选字。`#` 退一位，`*` 切换输入模式。

同频 FM 待机时可后台收短信，主页显示未读数。最近 10 条收发记录保存在内存中，关机清空。MDC1200 支持 ID 与联系人，普通 PTT 使用 MDC 首尾码时，在「首尾音」中选择 MDC。

## GPS、蓝牙与 APRS

| GPS 菜单预览 | GPS 位置页 |
| :---: | :---: |
| ![位置项直接显示有效经纬度](docs/screenshots/olafi-position-menu.png) | ![GPS 位置页显示纬度、经度、海拔和卫星数](docs/screenshots/olafi-gps-position.png) |
| 主页信标频率 | 内置信标间隔 |
| ![主页中央显示 APRS 信标绑定的发射频率及对应 B 路](docs/screenshots/olafi-beacon.png) | ![输入 5 到 3600 秒的信标间隔，0 表示关闭](docs/screenshots/olafi-aprs-timer.png) |
| APRS RX 报文 | GeoNav 实时方位 |
| ![APRS RX 列表中选中的测试台位置报文](docs/screenshots/olafi-aprs-rx.png) | ![GeoNav 显示目标呼号、最后位置更新时间、距离和方位](docs/screenshots/geo-live.png) |

| 内置 APRS 按 0 进入设置 | APRS Edit 切换位置来源 |
| --- | --- |
| ![内置 APRS 的设置、呼号、来源和位置快捷键](docs/screenshots/aprs-station.png) | ![在 Source 用左右键切换 GPS 和 MEM](docs/screenshots/aprs-source.png) |

在「定位蓝牙 → 位置」按 `MENU` 查看度分秒坐标。左右键切到详情页，查看 UTC 和首次定位用时。支持内置 GPS、蓝牙定位与 BLE 写频。内置 APRS 按 `6` 保存当前定位，按 `3` 查看或编辑。内置 APRS 和独立 APRS TX 都可按 `0` 打开 APRS Edit，统一设置呼号、SSID、坐标、路径、图标、信标备注和设备标识。

`Source` 选 `GPS` 会自动开启定位，未定位或失锁时暂停位置发包。选 `MEM` 固定使用保存的坐标。先按 `MENU` 确认，再按 `EXIT` 退出编辑器保存。

| 信标 | 在哪里运行 | 设置与关闭 |
| --- | --- | --- |
| 内置 APRS | 主页按 `# 2` 进入，退出后仍可后台发送 | 按 `5` 输入 5–3600 秒，输入 0 关闭，`MENU` 保存 |
| APRS TX | 只在独立 App 内运行 | 按 `3` 选 3、5、10、30 秒或 1、5、15、30、60 分钟，`#` 后按 `3` 关闭 |

两套信标共用台站配置，定时各自独立。内置信标绑定保存时的发射频率，换台或切换 A/B 不改变绑定，语音 PTT 优先。主页的 `APRS B 438.80000` 表示 B 路当前发射频率和信标一致。短间隔会增加耗电和发热，需要长时间运行时可选 30 秒或更长。

**内置 APRS**　按 `4` 写消息，默认填入当前收到的呼号和 SSID。确认收件人后再写正文。`*` 切换大写、小写、数字（呼号只用大写和数字），`#` 删除，左右移动光标，`MENU` 确认，`EXIT` 取消。正文最多 67 个 ASCII 字符。在接收页有有效位置时，`MENU` 直接进入 GeoNav，退出回到独立 RX。

**队友罗盘**　APRS RX 选中位置包按 `MENU`，或按 `3` 打开缓存的队友。GeoNav 北朝上，实心菱形和箭头表示选中目标，空心框表示其他队友。按 `1` 切换编号和呼号列表，左右键切换选中目标。编号视图按最远队友自动缩放。相距很近的点可能重叠。左上角 `~` 表示 Mic-E 模糊位置，按区域中心估算。时间是选中台上次有效上报距今的时长。

**本机位置**　RX 和 GeoNav 按 `0` 循环切换自动、MEM、GPS。自动优先使用 GPS，失锁后使用已保存坐标。手动模式只使用指定来源，缺少坐标时继续收包并等待。RX 的 A 表示自动，问号表示该来源暂不可用。GeoNav 反白来源表示手动。选择在本次使用期间有效，不改变发射信标配置。在内置 APRS 按 `3` 编辑坐标，按 `6` 保存当前定位。两个 App 均显示电压和估算百分比，空闲时约每秒采样，收包期间可能延后。

**暂存范围**　同一频率上依次收到的报文按呼号和 SSID 区分，最多保存 5 个台站的最新位置，与最多 5 条原始报文分开。超出时替换最久未更新的台站，导航中保留选中台。RX 按 `2` 清空。完全退出、连接 Studio 或关机后清空，未写入闪存。

![GeoNav 五个模拟台站同屏](docs/screenshots/geo-five.png)

## 频谱、卫星与广播

| 频谱与增益设置 | 卫星方位图 |
| :---: | :---: |
| ![频谱页面显示中心频率与四级增益](docs/screenshots/olafi-spectrum.png) | ![卫星跟踪页面显示方位角、仰角和斜距](docs/screenshots/olafi-satellite.png) |
| FM 广播 | Si4732 短波 |
| ![BroadcastFM 调频广播频率](docs/screenshots/olafi-fm.png) | ![SW Radio 短波 AM 接收界面](docs/screenshots/olafi-sw.png) |

- **频谱**　主页按 `8`，用 `1 / 7` 调步进，`5` 输入频率。频谱页的 PTT 用来监听峰值频率，`MENU` 选择增益项。
- **卫星跟踪**　从 Studio 导入最多 45 颗近地卫星的 TLE，手台运行 SGP4 计算轨道与多普勒频移。左右换星，`MENU` 切换列表与方位图，`#` 查看校正后的上下行频率。
- **FM 广播**　主页按 `# 0` 进入 BroadcastFM，短按 `*` 寻台，长按自动搜台并存台。
- **短波接收**　长按 `6` 选择 SW Radio，`0` 切换 AM、LSB、USB，`*` 开始或停止扫描，扫描时用左右键切换方向。`3 / 9` 不再启动搜台。FM 广播使用独立的 BroadcastFM。

## 安装与升级

1. **备份本机校准。** 确认机型和引导版本，正常开机，用桌面 Chrome 或 Edge 打开 [Olafi Studio](https://iittu.github.io/uvk10pro-Olafi-firmware/#flash)。连接 USB-C，点「读取校准」，保存两次读取比对一致的文件。
2. **刷主固件。** 关机后按住 PTT 开机进入 BL，选择「刷写主固件」中的设备。写完后松开 PTT，正常开机，点「读取开机版本」确认与网页所示版本一致。
3. **按需安装资源。** 展开「应用管理」，首次安装点「安装资源与所选 App」。仍在用旧版短波 App 时，点「更新短波广播」即可保留原设置并安装 SW Radio 3.2。使用共享配置或多人导航请点「更新 APRS 与导航」。

字库保存在片外存储中，更新主固件后会保留。若中文字库不完整，正常开机后点「检查并更新字库」。网页会检查机内版本和已有数据，字库阶段应答超时后会尝试重连，匹配同一资源包时跳过已核对的块。请等待弹窗报告完成后再断开。

[详细操作与验证范围](docs/olafi.md) · [版本记录](CHANGELOG.md) · [第三方来源](NOTICE) · [许可证](LICENSE)
