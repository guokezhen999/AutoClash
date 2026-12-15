# AutoClash: 一个基于Python的部落冲突(Clash of Clans)自动化脚本

## 本机网页启动台

在已能运行原有脚本的 Mac 上，保留原有 ADB、OCR、OpenCV、JDK 和 Android SDK 环境。在项目根目录执行：

```bash
venv/bin/python -m pip install -r requirements-web.txt
venv/bin/python -m autoclash.cli.web
```

用本机浏览器打开 `http://127.0.0.1:8000`。只运行一个服务进程，不使用热重载。界面刷新和切换设备不会中止任务，关闭网页也不会停止后台执行。退出服务用 `Ctrl+C`。

1. 连接 ADB 设备，将中文游戏保持在横屏 2560×1440 家乡页面。选择设备后点击「检测账号」。账号识别和切换复用原脚本，以 Supercell ID 显示名称为准，切号提交后仅检查家乡页面，不额外核验身份。
2. 勾选要运行的账号。用「批量配置」仅覆盖本次修改的字段，再按行调整。批量资源栏留空不修改，勾选清空可移除门槛，填 0 表示启用零门槛。设置和勾选自动保存在 `~/Library/Application Support/AutoClash/launcher.sqlite3`。重启服务后重新检测，按设备序列号和名称精确恢复，未检测到的账号不参加本轮执行。
3. 点击「启动任务」会实际操作当前设备，消耗物品、奖章、金币或进攻次数。各设备独立运行，同一设备依检测顺序逐个切号，按「出售 → 购买 → 都城 → 家乡」执行已开启的任务。出售与购买沿用三种物品的原脚本数量，出售统计为提交数量，购买核对奖章支出。都城执行剩余机会，沿用脚本内的游戏重启行为。运行时不要同时使用其他脚本控制该设备。
4. 家乡进攻至少填一项资源门槛，所有已填项均需达标。每场独立计算换人次数，首个对手不计为换人，上限为 0 只评估首个对手。最后一个对手仍未达标时尝试安全退出预览，结束该账号剩余场次。原搜索 CLI 默认仍不限次数。
5. 任务异常或购买未核实时跳过当前账号剩余任务；无法安全恢复家乡时终止当前设备队列。「立即停止」终止该设备工作进程及其本地子进程，不等待回营，不撤销已提交的操作，不自动续跑。请手动恢复游戏页面后再启动。

`autoclash/web/` 提供本机 API、SQLite 存储和无需构建的静态页面；`autoclash/runner/` 管理独立设备进程、队列和工作流适配。日志按运行记录保存，包含账号名称和任务结果，请妥善保护本机数据。

## ADB 设备层

使用 `python -m autoclash.device` 单步操作当前 Android 前台应用，不启动识别、切号或进攻。请先用 `adb devices -l` 确认设备，并在项目根目录运行：

```bash
source venv/bin/activate
export ANDROID_SERIAL=127.0.0.1:16512  # 替换为实际设备地址，也可在子命令前用 -s 指定
python -m autoclash.device screenshot cache/adb.png
python -m autoclash.device zoom in
python -m autoclash.device zoom out
python -m autoclash.device pinch 1280 720 150 480 --ms 500
```

`pinch` 参数为中心 X、中心 Y、起始半径、结束半径。两指水平对称移动，半径增大为放大。另有 `tap X Y`、`swipe X1 Y1 X2 Y2 --ms 400`、`keyevent 数字键码`。每条命令都会直接作用于当前设备，请先确认界面。坐标使用 Android 截图像素，不叠加 Mac 窗口偏移或 Retina 缩放。

Python 中可复用 `from autoclash.device.adb_device import AdbDevice` 和 `device = AdbDevice()`。`device.screenshot()` 返回 OpenCV BGR 数组并刷新 `device.size`；旋转屏幕或改变分辨率后请重新截图。

双指手势首次使用时需要 JDK 和 Android SDK（platforms、build-tools/d8，默认 `~/Library/Android/sdk`，可设 `ANDROID_HOME`）。本地编译结果缓存在 `~/.cache/autoclash`，通过 ADB 推送到 `/data/local/tmp/autoclash-pinch-*.jar`，按需用 `app_process` 运行，不安装 APK。使用 Android 内部输入接口，已在当前 MuMu API 32 上验证，其他系统版本可能不兼容。

## 项目结构

- `autoclash/device/`：ADB 截图、触控和双指手势。
- `autoclash/vision/`：家乡、掉线、对手和战场识别，以及 OCR。
- `autoclash/workflows/`：重连、搜索对手和战斗流程。
- `autoclash/cli/`：命令行入口。
- `cache/`：本地截图、参考图和执行记录。

## 单步命令

```bash
python -m autoclash.cli.home --image cache/home_live.png
python -m autoclash.cli.opponent --image cache/search_menu.png
python -m autoclash.cli.reconnect --help
python -m autoclash.cli.search --help
python -m autoclash.cli.battle --help
```

`autoclash.cli.search` 默认只读。加 `--execute` 时至少指定一个最低值：`--gold`、`--elixir`、`--dark-elixir`。所有指定项达标后自动缩放、下兵，否则点击「下一个」继续搜索，持续消耗金币。搜索和战斗使用 `res/template/army/` 中的头像模板，可用 `--templates` 指定目录。

## 检测与切换账号

```bash
python -m autoclash.cli.detect_accounts --image cache/switch_account
python -m autoclash.cli.switch_account --image cache/switch_account MyHome36
python -m autoclash.cli.detect_accounts -s "$ANDROID_SERIAL"
python -m autoclash.cli.switch_account -s "$ANDROID_SERIAL" MyHome36
```

适用于 2560×1440 中文界面。点击左上角头像 → 设置 →「打开」左侧的切换图标。检测按列表顺序返回 Supercell ID 显示名、村庄名和大本营等级，看到「登录 Supercell ID」即结束，否则在右侧列表向上滑动查看更多账号。检测结束或未找到目标时关闭面板并返回家乡，`PARTIAL` 表示未能完整读取列表。

切号使用第一行的完整 ID 显示名（区分大小写），不是村庄名。找到即点击，`SUBMITTED` 仅表示已提交点击，不代表新村庄已加载。`--image` 只识别截图，不连接设备。

真机测试分别记录在 `cache/test_runs/detect_accounts_*/` 和 `cache/test_runs/switch_account_*/`，包含页面截图、`events.jsonl` 和 `result.json`。

## 扩展战斗模板

将头像保存为 `res/template/army/分类/单位名.png`，下次运行自动加载，无需改代码。`--templates` 指向包含分类子目录的根目录，旧版平铺模板需先移入对应分类。文件名（不含扩展名）在各分类间必须唯一。

| 子目录 | 示例 | 行为 |
| --- | --- | --- |
| `兵种/` | `陨石哥伦.png` | 从左到右，按数量放置 |
| `英雄/` | `大守护者.png` | 随机顺序放置，每位一次；下兵完成后随机释放技能 |
| `攻城机器/` | `部队发射器.png` | 英雄之后放置一次，出现血条后不再点击 |
| `法术/` | `图腾法术.png` | 下兵后、英雄技能前，按剩余数量在禁放区内从画面中心向外施放图腾法术；其他法术只识别 |

图腾法术使用下兵时识别的红线内侧区域，排除全部可下兵位置。接续战斗时若无法识别禁放区，则跳过图腾法术，继续英雄技能流程。

从 2560×1440 原图底栏裁剪头像，避开数量、等级、血条和动态特效。参照同类模板的取景位置：兵种和法术约 126×84，英雄约 72×116，攻城机器约 122×112（宽×高）。数量和血条检测依赖头像中心，建议先离线核对位置、相似度和数量：

```bash
venv/bin/python -m autoclash.cli.battle --image cache/battle_reference.png
```

只处理本局匹配到的卡槽，未匹配的模板或没有模板的单位会跳过。同一位置优先保留相似度最高的模板。未识别到可部署单位时停止。下兵后每隔 3～9 秒随机点击一位英雄，跳过灰色头像；若启动时已全部放置，直接进入技能阶段。`python -m autoclash.cli.battle -s 设备地址` 只检查卡槽，加 `--execute` 才执行。

## 战斗结束与回营

下兵和技能流程完成后自动监测摧毁率。连续 20 秒不变、至少 3 次有效读数且仍处于战斗中时，点击左下红色「放弃」或「结束战斗」，识别确认弹窗后点击「确定」。未获胜时放弃可能损失奖杯。摧毁率变化或识别中断会重新计时，100% 时等待自然结算。可在 `autoclash/workflows/battle.py` 修改 `STALL_SECONDS`。

自然结算和主动结束均识别并点击「回营」，点击后本次流程结束。`autoclash.cli.battle --execute` 也支持从确认弹窗或结算页接续。等待结算最多 210 秒，点击结束或确定后各等待最多 30 秒，超时停止并报错。

## 限时活动奖励（默认关闭）

`battle` 和 `search` 均可加 `--event-rewards` 开启。识别战斗中和结算时的「选择一项奖励」弹窗，只选标有「活动货币」的卡片，优先符石，否则从左到右选第一项活动货币。选完后继续战斗或识别回营按钮。活动结束后去掉该参数即可。

```bash
venv/bin/python -m autoclash.cli.battle --image cache/home_battle/20261213_111416.png --event-rewards
venv/bin/python -m autoclash.cli.battle -s 设备地址 --execute --event-rewards
```

## 出售魔法物品

适用于 2560×1440 中文家乡或已打开的魔法物品背包。`--image` 仅离线识别；`-s` 会立即卖光资源药水、时光钟楼药水和壁垒之戒，无法撤销。

```bash
venv/bin/python -m autoclash.cli.sell_magic_item --image cache/sell_magic_items
venv/bin/python -m autoclash.cli.sell_magic_item -s 设备地址
```

严格按资源药水、时光钟楼药水、壁垒之戒的顺序处理，先找当前页，找不到或数量栏未露全才滑动，灰色图标跳过。详情标题不符或无法识别时，关闭详情并重新截图定位。连续 3 次不符则跳过该物品并继续，最终返回 `PARTIAL` 和 `skipped` 列表。

标题匹配后才从点击前的背包截图读取一次库存。首次确认页核对物品后，剩余次数复用三个坐标，点击间隔 0.2 秒，循环内不截图或 OCR。每种结束后重新定位下一种，最后关闭背包返回家乡。`submitted` 是提交次数，不代表实际成交数量；卡顿、漏点或界面变化可能导致误触。记录在 `cache/test_runs/sell_magic_item_*/`。

## 购买魔法物品

适用于 2560×1440 中文家乡或每周精选商店。`--image` 只离线识别；`-s` 会立即使用突袭奖章购买，不会出售物品。

```bash
venv/bin/python -m autoclash.cli.buy_magic_item --image cache/buy_magic_items
venv/bin/python -m autoclash.cli.buy_magic_item -s 设备地址
```

从家乡先向左上拖动，定位商人帐篷，进入每周精选的突袭奖章页。按商店顺序只买时光钟楼药水、资源药水、壁垒之戒。每种只读一次剩余次数（`1/3` 买一次，戒指 `×5` 是每份数量），首次核对弹窗物品、奖章和单价，后续复用坐标连续点击，不再截图或 OCR。灰色商品跳过，结束关店返回家乡。

`submitted` 是提交次数，不代表实际成交数量。卡顿或库存不足可能影响连续点击。无法确认的商品记入 `skipped`，运行记录位于 `cache/test_runs/buy_magic_item_*/`。

## 都城突袭

确认页只识别「立即进攻」和「进攻」按钮，进场前不检查阵容。进入战斗后复用家乡的模板匹配、区域采样和中心法术选点，只区分 `res/template/capital/兵种/` 和 `res/template/capital/法术/`。新增模板时，从 2560×1440 战斗截图截取头像中上部（以头像水平中心为准，参考尺寸 126×80，避开数量、等级和边框），保存为 PNG 后重新运行。请在实战前备齐本次阵容的模板，未匹配的卡片不会被投放。

适用于 2560×1440 中文界面，不限定兵种名称、数量或法术槽位顺序。默认只读，`--execute` 可从家乡、部落都城、「下次突袭」弹窗、都城结算页或突袭地图开始，可能连续消耗多次突袭机会（单次运行最多进攻 6 次）。识别到绿色「下次突袭」按钮时点击一次；若已进入突袭地图则直接读取次数，若回到部落都城则点击「突袭地图」。

```bash
venv/bin/python -m autoclash.cli.capital --image cache/capital_battle
venv/bin/python -m autoclash.cli.capital -s 设备地址
venv/bin/python -m autoclash.cli.capital -s 设备地址 --execute
```

从家乡执行时，先将画面缩至最小，再向上滑动屏幕直到地图底部。读取热气球剑标旁的白色或黄色数字，零次时停止；剑标明确但数字不清时进入突袭地图读取次数。地图确认有剩余次数后，先选当前屏幕摧毁率最高的未完成区域（包括 0%，排除 100%），仅当前屏没有目标时才滑动。复核选中百分比后进攻。

识别白线和浅色地面生成下兵掩码，按密度选择同侧区域，识别成功即下兵，不等待倒计时。法术独立从屏幕中心向外选取非下兵区落点，距离识别到的下兵区至少 180 像素，法术点间距至少 96 像素。无可靠落点时重新取帧，不回退到贴边投放。

确认已识别兵种与法术全部耗尽后重启 `com.supercell.clashofclans`，最多等待 90 秒。若已自然结算则不重启。遇到都城结算页时点击底部「地图」，重新读取突袭地图右下角次数：大于 0 时重新选城进攻，等于 0 时点击左下角「地图」→「回营」，无法识别时停止。重启后若直接进入家乡，则重新寻找热气球，继续执行直到次数用完。

## 离线检查下兵区域

把原始 PNG 截图放入 `cache/datasets/deployment/raw/`，运行 `venv/bin/python -m autoclash.cli.deployment`。该命令不连接设备，逐张独立识别，在 `cache/datasets/deployment/results/` 输出同名标注图和 `report.json`。可用 `--input` 和 `--output` 更换目录。

青色为根据禁放区与外侧地面色差、红色边界筛出的候选区域，黄色为实际选出的候选落点。报告中的坐标使用原图像素。未检出时记录 `reason`，读图失败时记录 `error`；任一情况都会在全部处理完后返回退出码 1。检出不等于已在游戏中验证。

## 代码仓库

https://github.com/guokezhen999/AutoClash
