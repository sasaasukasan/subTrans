# subTrans — 游戏字幕实时翻译（GUI 版）

> **下载（Windows 绿色版）**：[点击下载 subTrans-windows-x64.zip](https://github.com/sasaasukasan/subTrans/releases/latest/download/subTrans-windows-x64.zip)
> 解压后运行 `subTrans.exe` 即可，无需安装 Python。全部版本见 [Releases](https://github.com/sasaasukasan/subTrans/releases)。
> 翻译需要大模型 API Key（DeepSeek），在「翻译设置」页填写，或自动读取环境变量 `DEEPSEEK_API_KEY` / DSH 凭据。

任意窗口的英文（可扩展其他语言）字幕 → 本地 OCR → 翻译 → 游戏画面顶部的**置顶透明字幕窗**。
当前是 **P0–P5 全部完成**：选窗口 / 框选区域 / 启停 / 识别历史、显示样式、翻译设置、可打包成绿色版 exe。**没有托盘、没有全局热键**：点 × 就是退出。

![首页](out/dash_home.png)
![显示样式](out/style_page.png)
![翻译设置](out/translate_page.png)

## 现在能做什么

| 能力 | 状态 |
| --- | --- |
| 选择任意窗口作为识别目标（进程/标题/客户区大小） | ✅ |
| 首页下拉框直接选窗口（按进程/标题/客户区大小），不用再跳页 | ✅ |
| 全屏框选识别区域（框选时自动隐藏本软件窗口），自动换算成窗口内的归一化坐标 | ✅ |
| 开始/停止，下方是**字幕识别历史**（时间戳 + 原文在上、译文在下，最新在底部自动滚动） | ✅ |
| WinOCR（本地，en-US）→ 翻译（DeepSeek API，带上下文与术语表） | ✅ |
| 置顶透明字幕窗：白字黑边、固定尺寸无残影、随窗口重定位 | ✅ |
| 进程窗口不在前台时自动暂停，并**把字幕窗一起隐藏**（切回游戏自动恢复） | ✅ |
| 彩色日志页（暂停滚动 / 只看错误 / 导出） | ✅ |
| 显示样式页：字体/字号/字重/行距/描边/颜色/背景/宽度/行数/对齐/偏移，实时预览 + 立即生效 | ✅ |
| 翻译设置页：API 参数、测试连接、上下文与节奏、术语表编辑/导入导出（只走 API，本地模型已隐藏） | ✅ |
| 运行中改翻译设置即时生效（只重启翻译线程，识别不中断） | ✅ |
| 打包成绿色版 exe（PyInstaller onedir，免 Python 环境） | ✅ |
| 内置自检 `subTrans.exe --check`（资源/OCR/Qt/密钥一次性体检） | ✅ |

## 安装

已经建好 `.venv`（Python 3.11），如需重建：

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple/
```

> 国内建议加清华镜像，官方源在部分网络下会超时。

## 启动

| 方式 | 命令 |
| --- | --- |
| 双击（无控制台） | `subTrans.bat` |
| 带控制台，能看到日志和报错 | `subTrans-debug.bat` |
| 命令行 | `.venv\Scripts\python.exe app.py` |
| 无界面调试 | `.venv\Scripts\python.exe app.py --cli`（`--once` 单帧、`--no-translate` 只 OCR） |
| 打包后的绿色版 | `dist\subTrans\subTrans.exe`（整个文件夹一起拷） |

## 使用流程

首页从上到下就是使用顺序：**选窗口 → 框选区域 → 开始识别**。

1. 打开游戏，**先让游戏在前台**（抓屏只能看到最前面的画面，遮挡会抓到别的内容）。
2. 启动 subTrans，在首页「选择进程」下拉框里选游戏（列表按窗口大小排序，右侧有「刷新」）。
3. 点 **框选区域**：软件窗口会自动隐藏，鼠标在屏幕上拖出字幕所在的长条，松开即保存（Esc 取消）。区域保存在窗口内百分比坐标，换分辨率/换窗口位置都跟着走。
4. 点 **开始识别**，切回游戏，字幕窗会出现在对话框上方。
5. 停止：首页「停止」。**停止是异步的**，按下去马上就恢复按钮，旧的识别线程在后台收尾（通常 0.2 秒内）。
6. 直接再点「开始识别」即可重新开始：上一轮的 OCR 缓存、定稿计时器、半句状态、翻译上下文和 API 缓存都会清空，第二轮和第一次跑完全一样。
7. 关掉游戏（进程消失）时会自动停止并把字幕窗一起收起，同时把「选择进程」下拉框刷新一遍，已经关闭的进程不会残留成可选条目。

**切走就隐藏**：游戏一旦不在前台（Alt+Tab、点别的窗口、最小化），识别立即暂停，字幕窗也跟着隐藏，不会有一块中文悬在桌面上；切回游戏后自动恢复上一句。

「区域」那一行右侧还有两个小按钮：**测试识别**（抓一帧看看 OCR 切得对不对）、**恢复默认区域**（回到字幕框位置的默认值）。

## 配置

配置在 `config/config.json`（首次启动自动生成，来自 `config/defaults.json`）。常用的几项：

| 键 | 含义 |
| --- | --- |
| `window.hwnd` / `window.title_contains` / `window.process` | 识别目标：优先 hwnd，其次标题/进程名 |
| `region.x0..y1` | 识别区域，相对窗口客户区的比例（首页「框选区域」自动写回） |
| `ocr.language` / `ocr.scale` / `ocr.contrast` | WinOCR 语言、放大倍数、对比度 |
| `dedup.hold_ms` | 一句话稳定多久后定稿翻译（默认 **150ms**） |
| `partial.enabled` | 渐进翻译（先说半句中文，定稿再覆盖）**默认 false**：已关闭，界面上的开关也隐藏了 |
| `translate.backend` | 固定 `api`。界面已不提供切换；真要恢复本地模型，改这里并填 `model_dir` |
| `translate.model_dir` | 本地模型目录（只在手动改 `backend` 时才有意义） |
| `translate.api.base_url` / `model` / `api_key` | 翻译服务；key 也可以放环境变量 `DEEPSEEK_API_KEY`，或复用 `~/.dsh/.credentials.yaml` |
| `translate.api.timeout` / `temperature` / `context_lines` / `warmup` | 超时秒数、采样温度、带几句上文、启动预热 |
| `overlay.*` | 字幕窗外观；图形界面在「显示样式」页，改动即时写回这里 |
| `glossary` | 人名/术语强制译法 |

## 显示样式页（P2）

左侧改参数、右侧立刻按**同一套绘制代码**重画预览（预览里的对话框是模拟的，字幕位置规则和游戏里一致）。

| 分组 | 可调 |
| --- | --- |
| 字体 | 字族、字号（物理像素）、字重、行距 |
| 描边与颜色 | 描边粗细/颜色、文字颜色、渐进翻译时的「半成品」颜色 |
| 背景 | 透明开关、背景色、不透明度、圆角 |
| 布局 | 最大宽度、最多行数、对齐（居中/左/右）、水平/垂直偏移 |

- 改动立即生效并自动保存到 `config/config.json`（右下角会提示「已保存」）。
- 想预览真实效果：看「显示样式」页右侧的预览面板（和游戏里 1:1 同样的字体、描边、换行、位置关系），改任何一项都会立刻重绘。
- **「恢复默认」**回到 `config/defaults.json` 里的样式。
- 换行规则：中文标点不会出现在行首（）。，！？等会挤在本行末尾），括号/引号也不会孤立在行尾。

## 翻译设置页（P3）

> 现在只支持 API 一种后端（本地模型已从界面移除）。

| 分组 | 内容 |
| --- | --- |
| API 设置 | 接口地址、模型（可选 `deepseek-chat` / `deepseek-reasoner`）、API Key（密码框 + 显示）、超时、temperature、上下文句数、启动预热 |
| 测试连接 | 用一句示例台词真的发一次请求，只显示结果，不改任何设置；失败原因会进状态栏和日志页 |
| 节奏 | 定稿等待（OCR 文本稳定多久算说完，30–3000ms）。（半句翻译已关闭，相关控件隐藏） |
| 术语表 | 两列表格，可增删行、导入/导出 JSON、一键恢复预设人名（Rikka=里香 等） |

- Key 优先级：本页填的 → 环境变量 `DEEPSEEK_API_KEY` → DSH 凭据 `~/.dsh/.credentials.yaml`；页面上会显示当前实际用的是哪一个。
- 点**「保存并应用」**立即写 `config/config.json`；**识别正在跑时**只重建翻译线程并热更新术语表，OCR 不会中断（日志里会出现 `[mt] backend=…（已应用新设置）`）。
- 「定稿等待」属于管线参数，**下次「开始识别」生效**。

## 故障排查

- **点了右上角 × 之后程序就没了**：这是现在的预期行为（没有托盘、不驻留后台）。
  - 任何时候按 **F10** 可以把主窗口叫回来，**F8** 开始/停止识别。

- **字幕窗一直显示「进程窗口不在前台」**：游戏没在最前面。抓屏是屏幕级截图，被浏览器/聊天窗口挡住时只能看到挡住的画面。
- **OCR 识别不到字**：区域没框对，或字号太小——调大 `ocr.scale`；也可试 `ocr.invert`。
- **翻译很慢 / 报错**：看「日志」页；现在只走 API，没有 key 时首页会直接提示「没有可用的 API key」，不会静默回退本地模型。
- **一切位置看起来偏了 1.5 倍**：这是 150% 缩放屏幕上坐标换算的问题，已按设备像素比处理；如仍有偏差，看首页「区域」那行的屏幕坐标是否与预览一致。


## 打包成 exe（P5）

双击 `tools\build_exe.bat`，或者：

```bat
.venv\Scripts\python.exe -m pip install pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple/
.venv\Scripts\python.exe -m PyInstaller subTrans.spec --noconfirm
```

产物：

```
dist\subTrans\subTrans.exe        主程序（无控制台窗口）
dist\subTrans\_internal\          运行库（必须和 exe 一起拷）
dist\subTrans\config\config.json 首次运行自动生成，改设置就写这里
```

- **绿色版**：整个 `dist\subTrans` 文件夹拷到任何地方都能用，不需要装 Python。
- **不写系统目录**：配置只落在 exe 旁边；删掉 `config\config.json` 就恢复默认。
- **体积**：约 310 MB（PySide6 94M + OpenCV 126M + winsdk 37M + numpy 27M）。想再瘦可以自己加 `--exclude-module`，但 OCR 那几块不建议动。
- **首次运行**：Windows 可能弹 SmartScreen「未知发布者」——这是没做代码签名的正常现象，点「更多信息 → 仍要运行」。
- **自检**：`subTrans.exe --check`，结果同时写到 exe 旁边的 `selfcheck.log`（无控制台的 exe 也能看）。
- **源码版和 exe 版共用同一份配置格式**：在源码里调好的样式，拷 `config\config.json` 过去即可。

## 拖动字幕位置

字幕默认**锁定且鼠标穿透**（点上去等于点在游戏里）。想挪位置：

1. 把鼠标移到字幕框上（或它正上方一点点），字幕正上方会**淡入**一个锁形小钮；
2. 点它 → 变成蓝色开锁图标，此时字幕框**可以按住左键拖动**（按住时框底会淡化加深，松开恢复）；
3. 拖到位置松手即自动保存：位移折算成 `overlay.x_offset / y_offset`（相对框选区域的物理像素偏移），写进 `config.json`；
4. 再点一次小钮 → 上锁，恢复鼠标穿透。

要点：

- 解锁状态**不落盘**：每次启动都是锁定，避免哪天忘了锁、字幕挡住鼠标。
- 位移是相对"框选区域"的，所以换游戏窗口大小、重框区域都不会丢位置。
- 拖动时新字幕照样刷新，但窗口尺寸不会跟着跳（不会闪）。
- 鼠标移开后小钮会淡出，需要时再把鼠标移回字幕上即可。

## 智能断行

字幕放不下一行时不是「到边就断」，而是按语义断：

- **标点优先**：优先断在 `，。！？；：、…` 之后，不会把标点甩到行首；
- **行长均衡**：动态规划挑整体最「齐」的切法，不会出现一行特别挤、下一行一个字；
- **禁则**：行首不出现 `）】」』、，。！？` 等收尾标点，行尾不留下 `（【「『` 等开引号；
- **不拆人物名**：尽量不在「名字：」后面直接断行；
- **末段悬挂**：一行只差最后一个句号就能放下时，允许标点悬挂，不为一个字强行折行。

实现位置 `ui/caption_render.py` 的 `wrap_text()`（`_best_breaks()` 是代价函数 + 回溯）；
字幕窗和「显示样式」页的预览走同一套，所见即所得。

## 换图标

两处图标，来源不同：

| 显示位置 | 来源 | 怎么改 |
|---|---|---|
| exe 文件图标（资源管理器） | 打包时嵌入的 `assets/subTrans.ico` | 换 ico 后重新打包 |
| 标题栏 / 任务栏 | 运行时读 `assets/icon.png`（找不到才现画） | 换 PNG 后重启程序，不用打包 |

一条命令搞定（传入任意方形 PNG，自动去透明留白、加浅蓝圆角底、生成多尺寸 ICO）：

```
.venv\Scripts\python.exe tools\make_icons.py 你的图.png
```

产出 `assets/icon.png`、`assets/icon_plain.png`（透明底版）、`assets/subTrans.ico`。
想要透明底效果：把 `assets/icon_plain.png` 覆盖成 `assets/icon.png`。
改了 exe 图标记得重新打包：`.venv\Scripts\python.exe -m PyInstaller subTrans.spec --noconfirm`。

## 自测脚本（无需手动点）

```bat
.venv\Scripts\python.exe tools\gui_selftest.py        :: 假游戏窗口 -> 抓屏 -> OCR -> 翻译 -> 字幕窗
.venv\Scripts\python.exe tools\dash_selftest.py        :: 首页：下拉选窗口 -> 框选(隐藏主窗) -> 测试识别 -> 恢复默认
.venv\Scripts\python.exe tools\pause_hide_test.py      :: 真实管线：字幕出现 -> 切走隐藏 -> 切回恢复
.venv\Scripts\python.exe tools\style_selftest.py      :: 样式页渲染 + 控件改动是否落到字幕窗
.venv\Scripts\python.exe tools\style_screen_test.py   :: 样式对真实字幕窗的生效 / 清屏
.venv\Scripts\python.exe tools\translate_selftest.py  :: 翻译页渲染 + 真连一次 API + 保存/恢复默认
.venv\Scripts\python.exe tools\translate_apply_test.py :: 运行中改设置 -> 后端热重载、术语表生效、OCR 不中断
.venv\Scripts\python.exe app.py --check                 :: 环境自检（打包后同样可用：subTrans.exe --check）
```

截图落在 `out/`。

## 目录

```
app.py                 入口（--cli 走无界面模式）
core/                  管线（不 import Qt）：window 枚举、抓屏、预处理、OCR、settle 定稿、翻译、config
ui/                    PySide6 界面：state 桥、主窗、字幕窗、框选器、识别历史
ui/pages/              首页 / 显示样式 / 翻译设置/ 日志
                       （首页 = 选窗口 + 框选区域 + 开始/停止 + 预览，区域页已并入首页）
ui/caption_render.py   字幕排版与绘制的唯一实现（字幕窗和样式预览共用）
config/                defaults.json + 运行时 config.json
assets/                图标（窗口与 exe 共用，打包时写进 exe）
subTrans.spec          PyInstaller 打包配置
dist/subTrans/         打包产物（绿色版，整个文件夹拷走即可）
tools/                 自测与调试脚本
```

旧的原型脚本在 `../flowers-subtrans/`，保持原样未动。

---

## 日语模块（已隐藏，代码保留）

> **当前版本不提供日语识别**：`core/features.py` 的 `JA_OCR_ENABLED = False`，
> 界面隐藏"源语言"，OCR 固定英文（Windows OCR）。下面的 PP-OCR 实现完整保留，
> 把开关改成 `True` 重新打包即可恢复。

### 实现说明（备用）

日语走 **PP-OCR**（PaddleOCR 官方模型的 ONNX 版，onnxruntime 推理），模型随包分发：
不需要装 paddlepaddle，也不需要系统日语语言包，复制文件夹到别的电脑就能用。

| 组件 | 文件 | 大小 |
| --- | --- | --- |
| 文本检测 | `ch_PP-OCRv4_det_infer.onnx` | 4.7 MB |
| 方向分类 | `ch_ppocr_mobile_v2.0_cls_infer.onnx` | 0.6 MB |
| 日语识别 | `japan_rec_crnn.onnx` + `japan_dict.txt`（4399 字） | 3.5 MB |
| 中英识别（备用） | `ch_PP-OCRv4_rec_infer.onnx` | 10.7 MB |

- 位置 `third_party/ppocr/`（打包后 `_internal/ppocr/`）；运行配置由程序生成到 `%TEMP%`，
  自动把模型路径替换成运行时绝对路径。
- **关键参数**：`Det.limit_type=max` + `limit_side_len=640`。字幕区域是长条（1500×140），
  默认 `limit_type=min` 会把短边放大到 736，白跑约 10 倍算力——这就是"900 ms/帧"的成因；
  改成按最长边下采样后 **51–77 ms/帧**，识别结果不变。
- 实测（1500×140 截图）：

```
リッカ、あなたは大丈夫？                            → 66 ms
彼女はつまずきながら、リッカの方へと歩いていった。  → 51 ms
```

- 英语仍走 Windows OCR：同样截图 PP-OCR 会把 `I` 读成 `|`，WinOCR 不会。
- `ocr.engine`：`paddle`（默认）/ `tesseract`（内置 tesseract，备选）/ `winocr`。
- 识别后按源语言清洗：日语去除字间空格、按标点切句；译名表支持日文键（`リッカ = 里香`）。
