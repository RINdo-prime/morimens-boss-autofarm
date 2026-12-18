<div align="center">

# 《忘却前夜》三周年 Boss 分身全自动刷取工具

**一键后台不抢鼠标挂机 · 同步适配「群星阖眼」与「诸世垂临」双活动 · 任意队伍通用**

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![Client](https://img.shields.io/badge/Client-Steam%2016%3A9-1b2838?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square)

**[📦 点此下载最新发行包 (Releases)](https://github.com/RINdo-prime/morimens-boss-autofarm/releases/latest)** · **[📖 保姆级上手指南](#保姆级使用指南4-步上手)** · **[❓ 常见问题排查](#常见问题排查faq)**

</div>

> [!WARNING]
> **风险与免责声明**：本工具仅使用标准 Win32 屏幕抓图、系统原生 OCR 与窗口消息投递实现纯外部 UI 自动化，不涉及内存读写、封包篡改或 DLL 注入。第三方自动化脚本仍存在违反游戏服务条款及被风控/封号的风险，请自行评估并承担使用风险。

---

## 核心特性

- **后台不抢鼠标挂机（默认开启）**：采用 `PrintWindow` 抓屏 + `PostMessageWithWindowPos` 窗口对齐消息投递，挂机时**不移动你的鼠标、不抢占当前软件焦点**，可将游戏放在浏览器或工作软件后方正常办公（唯一要求：**不要点最小化**）。
- **双活动零切换通用**：内置「群星阖眼」与「诸世垂临」双主页模板 + 标题 OCR 兜底，自动识别当前活动与 4 张 Boss 卡的 `剩余掉落次数 X/50`，跳过未解锁与已清零分身。
- **任意自动队开箱即用**：已内置全部 **12 张通用游戏按钮与主页模板**，支持 `1280×720` / `1920×1080` / `2560×1440` 等任意 16:9 分辨率自适应；只需在游戏内助战页设置好「筛选唤醒体」，即可适配任意队伍，无需重新采图。
- **长时挂机防呆保护**：
  - 详情页连刷加速：结算后留在当前 Boss 详情页直接 OCR 按钮上方次数秒开下一把，刷满 `0/50` 自动按 `ESC` 退回主页切换下一个 Boss，全部归零自动停机；
  - 吞字跳变守卫：中英文双引擎交叉校验 + 单局最多扣 4 次的物理跳变过滤，防止 `10/50` 误识为 `0/50`；
  - `AUTO` 点亮锁存：每局进图自动点亮 `AUTO` 后锁存，防止大招黑屏动画误把 `AUTO` 点关；
  - 重复命轮自动确认、连续 3 局次数不减少自动暂停并存调试截图、全局 **`F8`** 随时急停。

### 全自动循环流程

```mermaid
flowchart LR
    A["群星阖眼 / 诸世垂临<br/>扫描 4 卡剩余次数"] -->|"选剩余 > 0"| B["Boss 详情页<br/>OCR 次数 + 点「挑战」"]
    B -->|"读到 0/50<br/>自动按 ESC"| A
    B --> C["点「助战」<br/>选第 1 位安全区 +「上场」"]
    C -->|"遇重复命轮"| D["弹窗点「确认」"]
    D --> E["「调查」亮起进图"]
    C --> E
    E --> F["进图开启 AUTO<br/>确认亮起后锁存"]
    F --> G["胜利点「完成调查」"]
    G --> B
    A -->|"全部已解锁 0/50"| H["自动停机并汇总"]
```

---

## 保姆级使用指南（4 步上手）

### 第 1 步：准备环境与下载项目

1. **系统要求**：Windows 10 / 11（中文系统默认自带中英文 OCR 语言包）
2. **安装 Python 3.10+**（推荐 3.12 ~ 3.14）：前往 [python.org](https://www.python.org/downloads/) 下载安装，安装界面底部**务必勾选 `Add python.exe to PATH`**。
3. **下载本项目**：
   - **推荐**：直接前往 **[Releases 最新发行版](https://github.com/RINdo-prime/morimens-boss-autofarm/releases/latest)** 下载 `morimens-boss-autofarm-v*.zip` 并解压到不含特殊符号的文件夹；
   - 或命令行克隆：`git clone https://github.com/RINdo-prime/morimens-boss-autofarm.git`

### 第 2 步：一键安装依赖

双击解压目录中的 **`一键安装依赖.bat`**（自动安装 `numpy` 与 `pillow`，默认源失败时自动切换清华镜像源）。

> 本工具零重型依赖，不需要安装 OpenCV、PyTorch、ONNX 或 .NET 运行时，通常 10 秒内即可装完。

### 第 3 步：游戏内设置（首次运行前检查）

1. **画面设置**：Steam 版《忘却前夜》设为 **简体中文**、任意 **16:9 窗口模式**（推荐 `1280×720` 或 `1920×1080`，无边框亦可）；
2. **队伍准备**：配好一套进图开启 `AUTO` 即可稳定过关的队伍；
3. **设置助战筛选（关键）**：手动点进任意 Boss → 点「助战」→ 使用界面上方 **`筛选唤醒体`**，筛出与你当前队伍匹配的助战角色（如只筛神图队成员），确认列表中排在前面的是你需要的角色；
4. **停在活动主页**：退回到 **「群星阖眼」** 或 **「诸世垂临」** 的 4 张 Boss 卡片界面。

> [!IMPORTANT]
> 挂机期间你可以把浏览器、文档或聊天窗口盖在游戏上面正常使用电脑，但**切勿点击游戏窗口右上角的最小化按钮**（Windows 最小化窗口会暂停 D3D 画面渲染，导致无法抓图）。

### 第 4 步：双击一键开刷

| 脚本入口 | 适用场景 | 停止方式 |
| :--- | :--- | :--- |
| **`一键全自动刷分身.bat`** | **推荐日常使用**：保留一个小日志窗口方便看实时进度与剩余次数，**默认后台不抢鼠标** | 随时按键盘 **`F8`**，或直接关闭日志窗 |
| **`一键后台静默刷分身.bat`** | **彻底无黑框**：无任何命令行窗口，纯静默后台挂机（日志写入 `logs/`） | 按键盘 **`F8`**，或双击 **`一键停止刷分身.bat`** |
| **`一键停止刷分身.bat`** | 一键结束正在后台静默运行的挂机进程并清理 PID | — |
| **`一键校准模板.bat`** | 仅当游戏改版 UI、切换繁体界面或个别按钮无法识别时用于重新采图 | 关闭向导窗口 |
| **`一键安装依赖.bat`** | 首次使用一键安装 `numpy` + `pillow` | — |

---

## 常见问题排查（FAQ）

| 现象 | 原因与解决方法 |
| :--- | :--- |
| 双击 `.bat` 提示 `python 不是内部或外部命令` 或按任意键窗口消失 | 未安装 Python、安装时忘勾 `Add python.exe to PATH`，或未先运行 **`一键安装依赖.bat`**。脚本现已自动兼容 `python` 与 `py -3` 并会在关闭前打印具体报错原因与日志路径。 |
| 挂机没反应 / 日志报 `wait:window_unavailable` | 游戏窗口被最小化了，或窗口标题不是 `忘卻前夜 Morimens`。还原游戏窗口（允许被其他软件遮挡，但不能最小化）。 |
| 后台模式偶发点不动游戏按钮 | 若游戏以管理员权限启动，请**右键以管理员身份运行** `.bat`；也可切成 `1280×720` 窗口模式，或命令行加 `--foreground` 切回前台点击模式（或在 `config/settings.json` 中将 `background_input` 改为 `false`）。 |
| 日志出现 `pause:unknown_timeout` 或 `pause:battle_timeout` | 前者表示持续未识别画面（默认 45 秒），后者表示战斗超时（默认 600 秒）。请保留末行中的版本、`last=` 所示上一步、最后 60 行日志和 `debug=` 指向的截图，分享前遮住 UID。 |
| `wait:network_loading` 或 `pause:network_timeout` | 超时检查识别到「网络通信中」后，最多额外等待一次，默认总计 90 秒。恢复后自动继续，仍未恢复请检查连接。识别中文提示依赖 Windows 中文 OCR，未识别的界面按普通超时处理。 |
| `pause:sync_lost` 或 `pause:update_required` | 游戏失去同步时请重新登录，提示更新时请重启游戏完成更新。返回活动页后再启动脚本。 |
| `wait:capture_blocked` 或 `pause:capture_blocked` | 抓屏失败，请将游戏窗口切到前台并保持可见。持续失败时脚本会停止，不会保存无效画面。 |
| 如何判断 AUTO 是否点亮 | `wait:auto_candidate` 表示正在复核文字轮廓，`wait:auto_input_failed` 表示输入失败，`click:auto_off` 表示已尝试开启，`wait:in_battle_auto_on` 表示识别到点亮。演练模式不会发送点击。 |
| AUTO 已亮，但日志显示 `confirmed=False` | 检查 `auto_on` 后的诊断。`missing_spec` 表示缺少校准条目，`missing_file` 表示缺图片，`invalid_roi` 表示搜索区域无法容纳模板。请将完整发行包解压到新目录，先用默认配置测试。若手动校准，请分别采集灰色和亮色 AUTO 的文字，尽量排除场景背景。 |
| 网络较卡时点助战/切换界面节奏太快 | 脚本现已强制等待「选择助战」列表加载完毕后再选人，不会误点编队唤醒体；如需手动放慢每步点击间隔，可修改 `config/settings.json` 中的 `click_cooldown_sec`（默认 `1.2` 秒，可调为 `2.0`~`3.0`）与 `poll_interval_sec`（默认 `0.8` 秒），或启动时加 `--cooldown 2.5`。 |
| 助战页没选到人 / 点进了角色详情 | 请确认游戏内已开启 **`筛选唤醒体`**，且游戏画面为标准 16:9 比例。脚本默认点击助战第 1 行左侧安全空白区 `(0.385, 0.287)`，已避开左侧头像详情与右侧命轮图标。 |
| 遇到异常自动暂停了怎么排查 | 查看 `logs/` 下最新的 `run_*.log`。如果日志里有 `debug=` 路径，可打开对应截图检查卡在哪一步。 |

---

<details>
<summary><b>⚙️ 进阶配置与命令行参数（点击展开）</b></summary>

### 常用命令行

```powershell
# 1. 仅测试当前打开的活动识别与 4 个 Boss 剩余次数 OCR（不发送任何点击）
python main.py --test-hub

# 2. 演练模式（打印每一步会做什么，但不发送点击）
python main.py --dry-run

# 3. 指定刷取顺序 / 限制局数 / 指定活动
python main.py --bosses 2,3,4
python main.py --max-runs 10
python main.py --event qunxing     # auto(默认双活动) | qunxing | zhushi

# 4. 网络较卡时调大每步点击冷却间隔（单位：秒）
python main.py --cooldown 2.5 --poll 1.2

# 5. 临时切回传统前台 SendInput 点击模式（会移动鼠标并置前游戏）
python main.py --foreground
```

### `config/settings.json` 常用参数

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `background_input` | `true` | `true` = 后台不抢鼠标 (`PostMessageWithWindowPos`)；`false` = 前台模拟鼠标 |
| `click_cooldown_sec` | `1.2` | 每次点击后的最小冷却间隔秒数，网络较卡可调大至 `2.0`~`3.0` |
| `poll_interval_sec` | `0.8` | 每轮截屏与状态检测的间隔秒数 |
| `event_mode` | `"auto"` | `"auto"` 自动识别群星阖眼与诸世垂临；可限定 `"qunxing"` / `"zhushi"` |
| `support_select_mode` | `"first_filtered"` | `"first_filtered"` 直选游戏内筛选后的第 1 位；`"match_portrait"` 按头像模板匹配 |
| `boss_order` | `[1, 2, 3, 4]` | 从左到右的 4 张 Boss 卡刷取优先级 |
| `defeat_action` | `"pause"` | `"pause"` 战败安全暂停；`"retry"` 点击专用返回按钮重开（受 `max_consecutive_defeats` 保护） |
| `battle_timeout_sec` | `600.0` | 单局战斗最长等待秒数，超时保存截图并安全暂停 |
| `max_non_decrement_runs` | `3` | 同一 Boss 连续 N 局剩余次数未减少则安全暂停，防止空刷 |

</details>

<details>
<summary><b>🎯 图形化模板校准向导说明（点击展开）</b></summary>

项目已内置全套 16:9 简中通用按钮模板，**正常情况无需重新校准**。如遇游戏更新 UI 样式或使用繁体客户端，可双击 **`一键校准模板.bat`**（或运行 `python main.py --calibrate`）：

1. 在左侧列表选择要更新的模板项；
2. 把游戏切到对应界面，按快捷键 **`F9`**（或点「截取游戏画面」）抓取冻结画面；
3. **鼠标左键拖拽**框选按钮/文字本体（尽量不要框进多余背景或动态数字）；
4. 若某结算画面是「点击空白处继续」，可用**鼠标右键**在画面安全空白处点一下单独指定点击位置；
5. 点「保存当前选区」，全部完成后可点「**实时识别测试**」当场验证匹配分数与 OCR 读数。

> 注意：`start_battle_btn`（调查）与 `support_confirm_btn`（上场）均启用了彩色校验，**必须在按钮亮起状态下采集**。

</details>

<details>
<summary><b>🛠️ 项目结构与本地开发测试（点击展开）</b></summary>

```text
morimens-boss-autofarm/
├── main.py                      # CLI 主入口、日志与参数解析
├── morimens_autofarm/
│   ├── config.py                # 配置与 16:9 默认坐标模型
│   ├── win32_io.py              # PrintWindow 抓屏、PostMessageWithWindowPos 后台输入与 F8 急停
│   ├── vision.py                # 纯 NumPy 彩色感知 FFT ZNCC 模板匹配与跨分辨率缩放
│   ├── ocr.py                   # 常驻双语 Windows.Media.Ocr 工作进程与 Boss 次数解析
│   ├── state_machine.py         # 优先级状态机与防呆守卫
│   ├── calibrate.py             # tkinter 图形化模板采集与实时测试向导
│   └── launcher.py              # pythonw 无黑框后台启停管理器
├── config/                      # 默认配置与 12 张内置通用按钮/主页模板
├── tests/                       # 56 项离线单元测试与脱敏真图 OCR 回归测试
└── 一键*.bat                     # Windows 原生 GBK+CRLF 一键入口脚本
```

运行全套测试：
```powershell
pip install -r requirements.txt pytest
python -m pytest -v
```

</details>

## License

[MIT](LICENSE)
