# AutoClash 使用手册

[返回 README](../README.md)

基于 Python 与 ADB 的《部落冲突》（Clash of Clans）中文界面自动化工具，提供多设备本机网页控制台与模块化命令行入口，支持多账号轮换、魔法物品买卖、都城突袭、家乡自动搜鱼与战斗，以及统一的异常弹窗与掉线恢复。

---

## 核心特性

- **分辨率适配**　当前使用 **1600×900 横屏、240 DPI**。程序以 `1600×900` 为基准，对不低于 `960×540` 的 16:9 横屏画面按比例换算触控坐标。
- **统一视觉与 OCR 层**：封装 `autoclash/vision/ocr.py` 与 `autoclash/vision/template.py`，在 macOS 上优先调用系统原生 Vision 框架识别中文与数字，不可用或单字符数字漏识时自动回退至 Tesseract。
- **拟人化触控与时序抖动**：通过 `autoclash/device/jitter.py` 为点击坐标、滑动轨迹、双指缩放与等待间隔提供带边界裁剪的随机扰动。
- **统一中断与弹窗拦截**：各工作流内置 `autoclash/workflows/interrupt.py`，自动处理掉线重连、更新提示（「可以更新啦！」）、联赛概况弹窗、「首领，欢迎回来！」弹窗、评分弹窗（「不再提示」）以及胜利之星/宝箱开启流程。
- **本机网页控制台**：FastAPI + SQLite + 零构建原生前端，支持多 ADB 设备并行调度、账号批量/单号配置、跨设备配置迁移、实时 SSE 日志与可选运行截图归档。

---

## 运行环境与安装

### 环境要求

- **系统**：macOS（推荐，可启用原生 Apple Vision OCR）
- **Python**：Python 3.10+（推荐 3.13），建议使用项目根目录下的 `.venv` 虚拟环境
- **设备设置**　当前使用 **1600×900 横屏、240 DPI**。真机开启 USB 调试，模拟器开启 ADB。
- **游戏设置**　打开中文版《部落冲突》，进入「设置 → 更多设置」，将「部署栏尺寸」调到**最小**，并**关闭雪花**。返回家乡，保持游戏在前台运行。
- **外部工具**：
  - `adb`（Android Platform Tools，确保在 `PATH` 中）
  - **JDK 与 Android SDK**（`platforms`、`build-tools/d8`，默认路径 `~/Library/Android/sdk` 或通过 `ANDROID_HOME` 指定）：仅双指缩放手势首次编译时需要
  - **Tesseract**（含 `chi_sim` / `eng` 语言包）：作为非 macOS 环境或单数字识别回退后端

### 安装依赖

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

---

## 项目结构

```text
AutoClash/
├── autoclash/
│   ├── device/          # ADB 截图、触控注入（touch/ 与 touch_client.py）、设备发现与坐标/时间抖动
│   ├── vision/          # 统一 OCR、模板匹配，以及家乡/对手/战斗/都城/账号/物品/弹窗识别
│   ├── workflows/       # 切号、搜索、战斗、都城、买卖魔法物品、宝箱、重连与统一中断编排
│   ├── runner/          # 独立设备工作进程、任务队列、工作流适配与运行截图记录器
│   ├── web/             # FastAPI 本机 API、SQLite 持久化与静态网页控制台
│   └── cli/             # 各功能单步与离线识别命令行入口
├── res/template/        # 1600×900 基准模板（account/、army/、capital/、chest/、magic_item/）
├── cache/               # 本地调试截图、参考图、离线数据集与单步测试记录
└── requirements.txt     # Python 依赖（视觉/OCR、网页控制台与商城奖励）
```

---

## 本机网页控制台

### 启动服务

在项目根目录运行：

```bash
.venv/bin/python -m autoclash.cli.web
```

浏览器访问 `http://127.0.0.1:8000`（仅允许本机访问，单进程运行，关闭或刷新网页不会中止后台任务，`Ctrl+C` 退出服务）。

### 主要功能

1. **设备管理**：
   - 自动发现已连接 ADB 设备，支持在侧边栏直接输入端口（如 `16384`）或 `IP:端口`（如 `127.0.0.1:16384`）连接模拟器/无线设备。
   - 在「设备设置」中可自动获取或手动指定设备分辨率、按 Supercell ID 名称跨设备迁移账号配置、或删除设备记录。
2. **工作区功能**：
   - **账号名称**：顶部可切换「Supercell ID / 村庄名」，浏览器会记住选择。村庄名为空时显示 ID，可在「编辑账号」中补填。统计页支持搜索两种名称；切号、统计合并和原始日志仍使用 Supercell ID。
   - **任务总览**：通过表头全选账号或按列勾选任务，实时展示各账号进度与 SSE 运行日志（支持结构化/纯文本视图切换、复制与下载 `.log`）。
   - **批量编辑**：打开时载入当前设备列表首个账号的配置，也可从单个账号设置中复制配置。点击应用后，所选账号的运行勾选、任务开关、进攻策略与资源门槛将统一覆盖。门槛留空表示不限，填 `0` 表示零门槛。
   - **账号配置**：点击「详情」查看运行状态、任务开关、都城设置和家乡进攻设置。点击「设置」或弹窗内的「编辑配置」可调整单个账号的配置。
   - **进攻设置**：「都城设置」可调整都城币捐献阈值。「家乡进攻设置」可调整满仓跳过比例、搜敌资源门槛和城墙升级参数。三种资源均达到设定百分比时跳过剩余家乡进攻。都城币超过阈值时先捐币再进攻。两项留空均表示关闭。新账号默认关闭满仓跳过，都城捐币阈值为 25,000。旧账号首次升级时沿用该设备最近一次普通任务的阈值。
   - 运行中编辑配置只影响下次启动，当前任务的待执行账号和后续循环继续使用启动时的配置。
   - **截图与日志** 在「运行配置」底部选择「不保存截图」「调试模式（仅报错截图）」或「保留关键画面」。设置按设备保存，下次运行、检测账号或查看联赛奖章时生效。调试模式只在报错时保存现场，正常完成、满仓跳过和达到换人上限都不保存截图。可在「历史记录」中预览、清理截图或导出文本日志。
   - **账号统计**：独立页面按 Supercell ID 名称跨设备合并，首次启动从现有运行记录导入。账号每轮开始执行计一次，排队未执行和检测账号不计；家乡、都城按实际记录的进攻次数累计，后续失败或中断不扣除。统计独立保存在本机数据库，删除设备或运行截图不会删除已统计的数据。
   - **特殊功能 → 查看联赛奖章** 可单独勾选账号或全选。每个账号只查一次，在家乡打开右侧商店，匹配顶部右数第二个荣誉商店图标，读取底部金色奖章旁的余额后返回家乡。查询不执行常规任务，不计入累计执行或进攻次数。可在「账号统计」查看各账号最近一次成功读取的余额、读取时间和余额合计。若读取失败，保留原有记录。
   - **特殊功能 → 部落战** 默认按指定的 1～2 个目标和下兵方向进攻，一星退出。选择「自动补星」后，另填起始序号。每次进攻前读取我方星数和进攻次数的分母，满星值为 `总次数 ÷ 2 × 3`。已满星时沿用固定目标，未满星时以起始序号为下限，优先选择当前画面中符合条件、序号最小的 0～2 星基地，当前画面没有可进攻目标时才滑动地图，按本次设置的方向下兵并等到自然结算。第 2 次序号留空时只打一次。战况无法确认或范围内没有可补星目标时回营，保留剩余次数。
   - **突袭奖章**：显示各账号在商店最近一次读到的余额和已知余额合计，悬停查看读取时间。首次升级会从保留的商店文字记录补入余额；之后随购买任务更新，不需要保留截图。未读到过余额的账号显示「—」，不计入合计。
   - **每周都城**：按本机时间每周五 15:00 换周。可按本周进度筛选账号；「重置全部账号本周都城次数」立即对所有账号生效，包括筛选外的账号。重置不影响奖章余额、累计统计、运行记录或游戏内进攻次数。
3. **任务执行与安全机制**：
   - 点击「检测账号」后，程序先读取 Supercell ID 显示名、村庄名与大本营等级，再逐个进入「我的简介」，点击分享图标和「复制」，从当前设备的剪贴板读取玩家标签。检测期间请勿手动切号或复制其他内容。识别出原账号时会将它安排在最后，账号列表顺序保持不变。
   - 在「运行配置」的账号名称旁可查看以 `#` 开头的玩家标签。重新检测按设备序列号和显示名恢复配置。标签读取失败时保留已保存的标签，详情见检测日志。
   - 点击「启动任务」后，会先识别当前已登录账号：若该账号在本次队列中，则直接原地开始以减少一次切号；各设备独立子进程并行运行，同一设备内按 **出售 → 购买 → 都城 → 家乡** 顺序执行。
   - 每个账号开始执行任务时，以及家乡进攻、部落战或都城突袭正常回营后，程序会先确认家乡画面，双指缩小一次，等画面稳定后再继续。关闭背包或商店时不会重复缩放。
   - 在账号设置或批量编辑的「家乡进攻策略」中可独立切换「自动捐献」（默认关闭）和「自动请求增援」（默认开启）。每场回营后，先捐献再请求。只开捐献时不会请求，两项都关闭时不打开聊天。
   - **流派与出兵** 在「家乡进攻设置 → 流派与出兵 → 详细配置」中新增流派，填写名称，选择必须检测到的全部兵种或任一兵种，再单独勾选要放置的单位。例如「龙球流」可要求同时检测到飞龙和气球兵，放置飞龙、气球兵、飞艇和狂暴法术。需要释放英雄技能时也要勾选对应英雄。
   - **匹配顺序** 通过「上移」「下移」调整优先级。每场只执行第一个命中的流派，建议把条件更具体的流派放在前面。未命中或未设置流派时使用「默认方案」，原有账号的放置单位会保留在这个方案里。单账号和批量编辑均可配置。
   - **攻城机器优先级** 在左栏选择默认方案或流派，在右栏勾选机型。拖动已选机器的图标卡片即可开启「自定义顺序」，也可以用 Tab 键聚焦已选机器后按方向键排序。例如把飞艇排在空中战车前面，程序会点击绿色白箭头打开「更换部队」，有飞艇就选飞艇，否则选空中战车。同种机器优先选左侧。未开启自定义顺序时，从左向右选第一台已勾选的机器。切换后会再次识别底栏，无法确认时跳过攻城机器。
   - **升级城墙** 在「家乡进攻策略」填写城墙升级阈值，留空关闭。每场搜敌前，金币或圣水任一储量占比超过阈值，就从建造列表选择白字价格最低的城墙，优先花储量占比高的资源。升级结束后点左侧空地退出建造，再判断是否满仓跳过。
   - 「升级城墙资源消耗」默认为 20%，预算为（当前金币 + 当前圣水）× 消耗比例，不计黑油。两种资源共用预算，每块只用一种资源支付，最多升级所选价位的剩余数量。比如两项合计 2,500 万、消耗比例 20%、单价 200 万，预算 500 万，最多升级 2 块。
   - 勾选「进攻后重进」时，家乡战斗在兵种、法术与英雄技能释放完毕 2 秒后关闭游戏，再等 2 秒重新启动回营。该模式下每个账号本次仅进攻 1 场。
   - 常规战按钮显示「进攻需等待」时，程序会点击右侧空地退出菜单，确认回营后跳过该账号本轮剩余的家乡进攻，继续后续任务。
   - 家乡进攻至少设置一项资源基础值。搜敌门槛 = 基础值 × 当前对手的战利品倍数（未识别到倍数时按 1 倍），所有已填项均需达标。例如金币设为 50 万，4 倍时要求至少 200 万金币。
   - 搜敌时识别到「下一个」就按当前画面判断，已设门槛的资源全部达标就进攻，未达标或读不全就换人。仅识别到红色「结束战斗」按钮时继续截图等待预览。点击后若未出现搜索画面、资源读数仍相同且按钮仍在，3 秒后重试。
   - 每场独立计算换人次数（首个对手不计为换人，重试点击计入次数），达到上限后尝试安全退出预览并结束该账号剩余场次。
   - 单个任务异常或购买未核实时会先恢复回营，再继续后续流程；若无法安全恢复家乡，则终止当前设备队列。「立即停止」会直接结束该设备工作进程及其本地子进程，不撤销已提交操作，请手动检查画面后再启动。

> 本地数据库与截图默认存储在 `~/Library/Application Support/AutoClash/`（`launcher.sqlite3` 与 `captures/`），其中包含账号名称、运行日志与截图，请妥善保管本机数据。

---

## 商城奖励

打开控制台顶部的 [商城奖励](http://127.0.0.1:8000/store)。这个页面独立于 ADB 设备和游戏任务，使用 macOS 默认 Chrome 个人资料的登录状态。

1. 点击「检测商城账号」。若弹出 Playwright 授权窗口，**不要选中任何标签页或标签组**，看到 “Nothing selected” 后点击 **Allow**。
2. 按昵称或邮箱搜索，勾选需要领取的账号，点击「领取所选奖励」。表头全选只影响当前筛选结果，清空选择会取消所有勾选。需要手动授权时，每批领取只授权一次。
3. 在「领取记录」中按账号查看时间、结果和物品。每次看到商城显示「已兑换」就会保存对应物品，刷新核对后标记为「已领取」。遇到「待复核」或「已中断」请先检查商城，已提交的操作无法撤销。

每批任务在一个独立 Chrome 窗口里依次切换账号。只领取「奖励之路」明确标为「可领取」的物品。Chrome 各窗口共用商城会话，运行期间请勿同时切换商城账号或运行商城 CLI。刷新或关闭控制台页面不影响后台任务。邮箱、昵称和网页领取记录保存在本机 `launcher.sqlite3`，不会导入以前的 CLI 记录。

首次配置时，在当前 Chrome 中安装 [Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm)。Playwright 已包含在 `requirements.txt` 中，无需创建单独的虚拟环境。

Web 服务仍使用 `.venv/bin/python -m autoclash.cli.web` 启动。默认手动授权；也可在 [商城奖励](http://127.0.0.1:8000/store) 页面的「Playwright 扩展令牌」卡片中直接绑定、更换或解除绑定（令牌以 `0600` 权限保存在本机 `~/Library/Application Support/AutoClash/playwright_extension_token`）。若未在网页绑定，终端环境变量 `PLAYWRIGHT_MCP_EXTENSION_TOKEN` 仍可作为回退生效。

也可以单独运行商城命令。把示例中的邮箱换成实际邮箱，去掉 `--preview` 后会实际领取。

```bash
.venv/bin/python -m autoclash.cli.workflows.store_accounts --manual --show-email
.venv/bin/python -m autoclash.cli.workflows.store_reward 'name@example.com' --manual --preview
```

## 命令行工具（CLI）

以下 ADB 命令均在仓库根目录使用 `.venv/bin/python` 运行。多数识别与执行命令同时支持：
- `--image <路径>`：离线识别单张 PNG 或目录，不连接设备
- `-s <设备序列号>`：操作指定 ADB 设备（运行前建议先 `adb devices -l` 核对）
- `--resolution <宽x高>`：指定设备分辨率（如 `1600x900`、`2560x1440`，默认自动适配）

### 1. ADB 设备层

单步执行截屏与触控，不涉及识别或业务流程：

```bash
export ANDROID_SERIAL=127.0.0.1:16384  # 也可在子命令前用 -s 指定
.venv/bin/python -m autoclash.device screenshot cache/adb.png
.venv/bin/python -m autoclash.device tap 800 450
.venv/bin/python -m autoclash.device swipe 800 600 800 300 --ms 400
.venv/bin/python -m autoclash.device zoom out
.venv/bin/python -m autoclash.device pinch 800 450 120 360 --ms 500
.venv/bin/python -m autoclash.device keyevent 4
```

触控注入（点击、滑动与双指缩放）会在首次使用时通过 `javac` 与 `d8` 编译 `autoclash/device/touch/*.java`，缓存至 `~/.cache/autoclash/` 并推送到设备 `/data/local/tmp/` 以常驻 `app_process` 进程调用，无需安装 APK；若本机缺少 Android SDK，点击与滑动会自动回退至 `adb shell input`。

### 2. 检测与切换账号

```bash
.venv/bin/python -m autoclash.cli.workflows.detect_accounts --image cache/switch_account
.venv/bin/python -m autoclash.cli.workflows.detect_accounts -s "$ANDROID_SERIAL"

.venv/bin/python -m autoclash.cli.workflows.switch_account --image cache/switch_account MyHome36
.venv/bin/python -m autoclash.cli.workflows.switch_account -s "$ANDROID_SERIAL" MyHome36
```

- 按左上角头像 → 设置 → 切换按钮打开 Supercell ID 列表，滚屏读取直至出现「登录 Supercell ID」。
- 切号匹配第一行的完整 Supercell ID 显示名（区分大小写），返回 `SUBMITTED` 表示已提交点击。
- 切号时，每次页面跳转最多等待 20 秒。每页账号列表有 20 秒加载并停止滚动，就绪后立即继续。网页任务点击账号后最多等待 90 秒进入家乡。首次查找失败或切号超时，流程会先回到家乡，再重新查找同一账号一次。

### 3. 家乡搜索与战斗

```bash
# 离线单帧识别
.venv/bin/python -m autoclash.cli.inspect.home --image cache/home_live.png
.venv/bin/python -m autoclash.cli.inspect.opponent --image cache/search_menu.png
.venv/bin/python -m autoclash.cli.workflows.battle --image cache/battle_reference.png
.venv/bin/python -m autoclash.cli.workflows.reinforcement --image cache/pipeline/reinforce
.venv/bin/python -m autoclash.cli.workflows.reinforcement --image cache/pipeline/require
.venv/bin/python -m autoclash.cli.workflows.upgrade_wall --image cache/pipeline/upgrade_wall

# 在家乡单独执行一次城墙升级，会消耗资源。省略 --execute 时只识别当前画面。
.venv/bin/python -m autoclash.cli.workflows.upgrade_wall -s "$ANDROID_SERIAL" --execute --threshold 85 --spend 20

# 战斗（默认只识别卡槽，加 --execute 才实际下兵）
.venv/bin/python -m autoclash.cli.workflows.battle -s "$ANDROID_SERIAL" --execute
.venv/bin/python -m autoclash.cli.workflows.battle -s "$ANDROID_SERIAL" --execute --event-rewards --restart-after-deploy

# 搜索并进攻（默认只读，加 --execute 且至少指定一项资源门槛才执行）
.venv/bin/python -m autoclash.cli.workflows.search -s "$ANDROID_SERIAL" --gold 800000 --elixir 800000 --execute
.venv/bin/python -m autoclash.cli.workflows.search -s "$ANDROID_SERIAL" --dark-elixir 8000 --restart-after-deploy --execute
```

- **下兵顺序**：先缩小视野并识别可部署区域，随机选定一侧，依次部署 `兵种 → 英雄（随机顺序） → 攻城机器`，随后从画面中心向外施放所选法术，最后按随机间隔释放已选英雄的技能。命令行默认施放图腾法术、克隆法术和狂暴法术。
- **战斗收尾**：默认监测摧毁率，若连续 `20` 秒（可在 `autoclash/workflows/battle.py` 调整 `STALL_SECONDS`）不变且至少有 3 次有效读数则点击「放弃/结束战斗」并确认回营；开启 `--restart-after-deploy` 则在兵种、法术与英雄技能释放完毕 2 秒后关闭游戏，再等 2 秒重新启动回营。
- **自动捐献** 回营后点击聊天中可见的绿色「增援」，在资源页点击非灰色卡片，消耗圣水或黑油。跳过灰色卡片和宝石捐献。自己的请求倒计时不影响捐献。
- **请求增援** 启用后点击「城堡+」和「发送」。出现倒计时、宝石价格或未识别到可用的「城堡+」时跳过请求。捐献和请求共用一次聊天，结束后收起。仅退出对手预览时跳过整个流程。
- **限时活动奖励** 加 `--event-rewards` 自动识别「选择一项奖励」弹窗，仅选标有「活动货币」的卡片（优先符石）。未识别到活动货币时不点击，等待弹窗自行关闭后继续，最多等待 210 秒。

### 4. 出售与购买魔法物品

控制台可分别勾选出售和购买的物品。命令行用 `--items` 指定物品 ID，多个 ID 用逗号分隔，如 `--items resource_potion,clock_tower_potion`。可选 ID 见[物品目录](../autoclash/vision/magic_item_catalog.py)。省略时，连接设备使用默认三项，离线识别检查全部物品。

> `-s` 模式会**立即消耗物品或突袭奖章**，操作不可撤销。

```bash
# 出售：依次卖光资源药水、时光钟楼药水、壁垒之戒
.venv/bin/python -m autoclash.cli.workflows.sell_magic_item --image cache/sell_magic_items
.venv/bin/python -m autoclash.cli.workflows.sell_magic_item -s "$ANDROID_SERIAL"

# 购买：定位商人帐篷，用突袭奖章依次购买时光钟楼药水、资源药水、壁垒之戒
.venv/bin/python -m autoclash.cli.workflows.buy_magic_item --image cache/buy_magic_items
.venv/bin/python -m autoclash.cli.workflows.buy_magic_item -s "$ANDROID_SERIAL"
```

两者均在详情/弹窗首次核对物品名称、数量或奖章单价后，复用坐标高速连续点击剩余次数；灰色不可用项自动跳过，完成后关闭面板返回家乡。

#### 查看联赛奖章

命令行仅输出当前账号的读数。要批量切号并保存到账号统计，请使用网页的「特殊功能」。

```bash
.venv/bin/python -m autoclash.cli.workflows.cwl_medal --image cache/cwl_medal
.venv/bin/python -m autoclash.cli.workflows.cwl_medal -s "$ANDROID_SERIAL"
```

### 5. 都城突袭

```bash
.venv/bin/python -m autoclash.cli.workflows.capital --image cache/capital_battle
.venv/bin/python -m autoclash.cli.workflows.capital -s "$ANDROID_SERIAL"
.venv/bin/python -m autoclash.cli.workflows.capital -s "$ANDROID_SERIAL" --execute
```

- 默认只读识别，`--execute` 支持从家乡、部落都城、「下次突袭」弹窗、都城结算页或突袭地图启动，单次运行最多连续消耗 6 次突袭机会。
- 优先选择当前屏摧毁率最高的未完成区域（排除 100%），识别可下兵掩码投放 `res/template/capital/` 中匹配到的兵种与法术；部队耗尽后自动重启游戏回地图继续，次数归零后返回家乡。

### 6. 弹窗恢复与敲宝箱

```bash
# 掉线重连检测（含「客户端和服务器不同步」，加 --reload 点击重载并等待回营）
.venv/bin/python -m autoclash.cli.workflows.reconnect -s "$ANDROID_SERIAL"
.venv/bin/python -m autoclash.cli.workflows.reconnect -s "$ANDROID_SERIAL" --reload

# 评分弹窗与敲宝箱（默认只读，加 --execute 执行点击）
.venv/bin/python -m autoclash.cli.workflows.chest --image cache/chest
.venv/bin/python -m autoclash.cli.workflows.chest -s "$ANDROID_SERIAL" --execute
```

有次数槽的宝箱（`CHEST_TAP`）支持擀面杖和锤子两种图标，按亮起的图标数量连点箱体，奖励页出现后点击「继续」。彩虹宝箱（`CHEST_SINGLE_TAP`）通过中央宝石锁扣识别，只点一次箱体，等到奖励页出现「继续」再点击。开箱动画期间不会补点。

### 7. 部落竞赛

在「部落竞赛配置」中勾选目标任务。正常模式优先接取勾选项，没有匹配项时随机接取一项再放弃。「只放弃不在范围的任务」模式会保留勾选项。达到积分上限后，可选择停止或切换到只放弃模式。

命令行连接设备后会直接执行接取或放弃操作。先用以下命令查看模式、积分和任务筛选参数。

```bash
.venv/bin/python -m autoclash.cli.workflows.clan_games --help
```

### 8. 离线检查下兵区域

```bash
.venv/bin/python -m autoclash.cli.inspect.deployment
```

默认读取 `cache/datasets/deployment/raw/` 下的 PNG，并在 `cache/datasets/deployment/results/` 生成叠加标注图与 `report.json`（可用 `--input`、`--output`、`--samples`、`--seed` 自定义）。

---

## 扩展模板规范

新增单位或法术模板时无需修改代码，按分类目录放入对应 PNG 即可自动加载；同一模板集内文件名（不含 `.png`）必须唯一。所有模板均基于 **`1600×900`** 逻辑截图裁剪，裁剪时请避开数量角标、等级数字、血条与动态特效：

| 目录 | 分类子目录 | 参考尺寸（宽×高） | 战斗行为 |
| --- | --- | --- | --- |
| `res/template/army/` | `兵种/` | 约 `79×52` | 从左到右按剩余数量部署 |
| `res/template/army/` | `英雄/` | 约 `45×72` | 随机顺序部署一次，下兵后随机释放技能 |
| `res/template/army/` | `攻城机器/` | 约 `26×70` | 英雄之后部署一次，出现血条后不再点击 |
| `res/template/army/` | `法术/` | 约 `79×52` | 默认勾选图腾、克隆和狂暴法术，其他法术可在方案中勾选 |
| `res/template/capital/` | `兵种/`、`法术/` | 约 `79×50` | 都城突袭按识别数量投放全部匹配单位与法术 |
| `res/template/chest/` | 无子目录 | `44×56` | 宝箱可用和已用槽位模板，擀面杖用 `tap_ready.png` / `tap_used.png`，锤子用 `hammer_ready.png` / `hammer_used.png` |
| `res/template/chest/` | 无子目录 | `140×156` | 彩虹宝箱的宝石锁扣（`rainbow_lock.png`） |

新增模板后建议先离线验证匹配位置、相似度与数量识别：

```bash
.venv/bin/python -m autoclash.cli.workflows.battle --image cache/battle_reference.png
.venv/bin/python -m autoclash.cli.workflows.capital --image cache/capital_battle
```

---

## 代码仓库

https://github.com/guokezhen999/AutoClash
