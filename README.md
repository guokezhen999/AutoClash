# AutoClash

AutoClash 用 Python 和 ADB 自动操作中文版《部落冲突》。在本机网页控制台里，你可以同时管理多台 Android 设备，让每台设备按账号轮流执行任务。

[快速开始](#快速开始) · [任务配置](#任务配置) · [商城奖励](#商城奖励) · [命令行](#命令行) · [完整使用手册](docs/guide.md)

## 主要功能

| 功能 | 支持的操作 |
| --- | --- |
| 账号管理 | 检测和切换 Supercell ID，批量编辑账号，跨设备迁移配置 |
| 家乡进攻 | 按资源门槛搜索对手，自动下兵、施法、释放英雄技能，回营后捐兵或请求增援 |
| 都城突袭 | 捐献都城币，优先攻打摧毁率最高的未完成区域，记录每周进攻次数 |
| 部落竞赛 | 筛选任务，设置积分上限和达标后的处理方式 |
| 物品与奖励 | 买卖魔法物品、开启宝箱、领取商城奖励 |
| 运行记录 | 查看实时日志、历史截图、进攻次数和奖章余额 |

## 快速开始

### 1. 准备环境

- 推荐使用 macOS，安装 [uv](https://docs.astral.sh/uv/) 和 [ADB](https://developer.android.com/tools/releases/platform-tools)。项目需要 Python 3.10+，下方示例使用 3.13。
- 双指缩放首次运行需要 JDK 和 Android SDK。macOS 优先使用 Apple Vision，其他系统请安装 Tesseract 及简体中文、英文语言包。
- **设备设置**　当前使用 **1600×900 横屏、240 DPI**。真机开启 USB 调试，模拟器开启 ADB。
- **游戏设置**　打开中文版《部落冲突》，进入「设置 → 更多设置」，将「部署栏尺寸」调到**最小**，并**关闭雪花**。返回家乡，保持游戏在前台运行。

### 2. 安装依赖

在项目根目录运行一次。

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

### 3. 启动控制台

```bash
adb devices -l
.venv/bin/python -m autoclash.cli.web
```

打开 [本机控制台](http://127.0.0.1:8000)，在侧边栏选择设备。若模拟器未列出，可直接输入 ADB 地址，例如 `127.0.0.1:16384`。

1. 点击「检测账号」，程序会逐个切号并复制玩家标签。完成后核对 Supercell ID、村庄名和标签。
2. 在「运行配置」中勾选账号和任务。多个账号使用相同策略时，可用「批量编辑」统一设置。
3. 点击「启动任务」，查看各账号的进度和实时日志。

关闭网页后任务仍会继续。要中止当前设备的任务，点击「立即停止」。要退出控制台服务，在终端按 `Ctrl+C`。

## 任务配置

每台设备按 **出售 → 购买 → 都城 → 家乡** 的顺序执行已勾选的任务。运行中修改配置，下次启动时生效。

- **魔法物品**　分别选择要出售和购买的物品。出售会卖光所选物品，购买会消耗突袭奖章，已提交的操作无法撤销。
- **都城突袭**　都城币超过设定值时先捐献再进攻。留空可关闭自动捐献。
- **家乡进攻**　至少填写一项资源门槛，所有已填项都达标才进攻。例如金币设为 50 万，遇到 4 倍战利品时，至少需要 200 万金币。
- **城墙升级**　金币或圣水储量超过设定比例时，在搜敌前升级城墙。默认预算为当前金币与圣水总量的 20%，阈值留空即可关闭。
- **部落竞赛**　勾选希望接取的任务。达到积分上限后，可停止接取，或只清理未勾选的任务。

遇到掉线或常见弹窗时，程序会尝试恢复。若无法返回家乡，当前设备会停止执行，其他设备可继续运行。

### 统计与日志

「账号统计」按 Supercell ID 汇总各设备的进攻次数和奖章余额。突袭奖章随购买任务更新，联赛奖章可在「特殊功能」中批量查询。

「历史记录」可导出日志、查看或清理截图。macOS 默认将数据库和截图保存在 `~/Library/Application Support/AutoClash/`，其中可能包含账号信息。

## 商城奖励

商城使用 Chrome 的登录状态，可独立于 ADB 设备运行。

1. 在 Chrome 安装 [Playwright 扩展](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm)，打开 [商城奖励](http://127.0.0.1:8000/store)。
2. 点击「检测商城账号」。若弹出授权窗口，保持未选中任何标签页或标签组，点击 **Allow**。
3. 勾选账号，点击「领取所选奖励」，在「领取记录」中核对结果。领取期间请勿手动切换商城账号。

## 命令行

以下示例在项目根目录运行。请将设备序列号替换为 `adb devices -l` 列出的值。

```bash
export ANDROID_SERIAL=127.0.0.1:16384

# 检测账号
.venv/bin/python -m autoclash.cli.workflows.detect_accounts -s "$ANDROID_SERIAL"

# 读取当前对手的资源，不执行进攻
.venv/bin/python -m autoclash.cli.workflows.search -s "$ANDROID_SERIAL"

# 查询当前账号的联赛奖章
.venv/bin/python -m autoclash.cli.workflows.cwl_medal -s "$ANDROID_SERIAL"

# 用本地截图测试战斗识别
.venv/bin/python -m autoclash.cli.workflows.battle --image cache/battle_reference.png
```

`search`、`battle`、`capital` 和 `upgrade_wall` 默认只识别画面，加 `--execute` 才会执行。**物品买卖和部落竞赛命令连接设备后会直接操作**，请先用 `--help` 核对参数。

## 项目结构

| 目录 | 用途 |
| --- | --- |
| [device](autoclash/device/) · [vision](autoclash/vision/) | ADB 截图与触控、文字识别和模板匹配 |
| [workflows](autoclash/workflows/) · [runner](autoclash/runner/) | 游戏操作流程、多设备调度和任务队列 |
| [web](autoclash/web/) · [cli](autoclash/cli/) | 网页控制台和命令行入口 |
| [res/template](res/template/) | 账号、兵种、法术、物品等识别模板 |

新增模板时，按 `1600×900` 基准截图裁剪 PNG，避开角标和动态特效。各类模板尺寸、离线验证方法和完整命令示例见[使用手册](docs/guide.md)。
