---
name: extract-coc-icons
description: 从 AutoClash 项目 res/apk 中的部落冲突 APK 离线提取或核对查询页英雄、装备、兵种、战宠、法术及联赛图标。适用于 SC6、SCTX 图集解析、静态 PNG 导出、版本更新与缺图排查。
---

# 提取部落冲突查询页素材

在 AutoClash 的 `res/apk/` 内执行。源包只读，生成文件集中在 `icons/`。仅在用户要求接入时，另行修改查询页、静态资源目录或装备分组。

## 运行

从仓库根目录进入工作目录。首次使用时创建独立环境，已安装依赖时复用。

```sh
cd res/apk
python3.11 -m venv .venv
.venv/bin/python -m pip install -r extract-coc-icons/scripts/requirements.txt
```

目录内只有一份 APK 时自动选择。有多份时把指定 APK 的路径作为位置参数传给脚本，避免按文件日期猜测版本。将文件名与 `assets/fingerprint.json` 里的素材版本分别记录。

```sh
.venv/bin/python extract-coc-icons/scripts/extract.py
.venv/bin/python extract-coc-icons/scripts/extract.py --check
```

只核对时直接执行第二条。两种模式均在本目录的临时目录重建整套素材。默认模式验证后更新同名输出，`--check` 逐字节比较 PNG、清单和预览页，差异返回非零。若发现多余 PNG，先核对是否为手工素材或已删除的条目，脚本不会自动删除。

## 核对结果

- 打开 `icons/index.html`，按中文或英文搜索，检查人物方向、装备透明边缘、联赛数字和部落战徽章。橙点只表示旧版静态目录缺图。查询页直接读取 `icons/manifest.json` 和 `icons/translations-en-zh-CN.csv`，通过 `/search_icons/apk/` 加载图标。CSV 单独维护，提取脚本不会覆盖它。
- `icons/manifest.json` 将中英文名、源表、内部名、导出符号、尺寸和相对路径对应起来。装备的 `allowed_heroes` 取自 APK。报告与 `autoclash/search/catalog.py` 的分组差异。
- 对照已验证的素材版本 19.32.20，共有 789 张图，涵盖原有的 356 张查询页基础素材（166 个军队条目、37 个玩家联赛、23 个部落战联赛、42 个夜世界联赛、23 个都城联赛、36 个玩家及部落标签、29 个家乡与夜世界大本营），以及新增分类的 433 张素材（都城之巅与子城区大本 16、经典联赛 23、部落战联赛大图 23、资源与货币 16、魔法物品 26、魔法零食 13、都城兵种与法术 36、活动兵种与法术 39、大本营守护者 3、村庄助手 4、宝箱与卡包 13、村庄护盾 6、表情 15、系统功能图标 26、通用 UI 图标 89、属性面板图标 41、部落徽章边框 19、基础皮肤头像 11、基础场景缩略图 14）。其他版本按实际表与目录核对，不强制套用这组数量。
- Git 应收录 `icons/`、本 skill 和项目入口 `.agents/skills/extract-coc-icons`。用 `git status --short -uall` 确认 APK、虚拟环境及临时产物不在待提交列表。

## 版本变化时排查

1. 在 [decoder.py](scripts/decoder.py) 查看容器解析。APK 按 ZIP 读取，从 `.scattachment` 头部获取逻辑路径与载荷偏移，按需加载 `sc/ui.sc`、`sc/buildings_cc.sc`、`sc/chiefs_journey.sc`、`sc/shop.sc`、`sc/emotes.sc`、`sc/hud.sc`、`sc/ui_bb2.sc`、`sc/medal_event_supertroop.sc`、`ui/sc/icons.sc` 及各自对应的 `*_N.sctx` 图集，也可直接解码 `assets/image/` 下的独立 `.sctx` 文件。不按附件哈希名匹配。
2. 逻辑 CSV 的 `Sig:` 前缀占 68 字节，语言表直接以 LZMA 开始。将 4 字节长度补为 8 字节后解压。用 `TID` 关联 `texts.csv` 与 `cn.csv`，通过 `IconSWF` 和 `IconExportName` 找到资源。部落战联赛小图用 `SmallIconExportName`，大图用 `IconExportName`；经典联赛用 `LeagueBannerIconHUD` 并结合 `IconExportName` 的 `TID_LEAGUE_*` 绘制罗马数字。
3. SC6 头后为 Zstandard 数据，解压后按带长度前缀的 FlatBuffers 解析名称、形状、动画、矩阵和 UV。SCTX 通过 FlatBuffers vtable 读取像素格式（支持 ASTC 4×4、6×6 等多种块尺寸）、宽高与数据长度，自动处理 Zstandard 压缩载荷与 16 字节对齐的未压缩载荷。
4. 递归合成静态帧，处理旋转、镜像、透明度和预乘颜色。优先选择 `idle` 帧，部落战按 `wl_tier_N` 选帧。玩家联赛数字取英文显示名末尾的等级，夜世界联赛、都城联赛与经典联赛按子对象 `TID_LEAGUE_*` 分别取中文数字（`1`–`5`）和罗马数字（`I`–`III`），均按徽章底板位置用包内字体渲染。内部 `rank3` 后缀并不等于显示等级 3。传奇 II、III 在此版本中共用同一底图。
5. [extract.py](scripts/extract.py) 按项目目录筛选核心军队条目，按 APK 表枚举五类联赛、两类标签、资源/魔法物品/零食/都城军队/活动单位/守护者/助手/宝箱/护盾/表情，并从多份 SC6 与直存 `.sctx` 补齐大本营、系统功能、通用 UI、属性面板、徽章边框及基础皮肤/场景素材。新增单位未进项目目录时，先比对逻辑表、翻译和实际导出名，排除同名活动、测试和防御单位。确认所需条目后再调整映射。
