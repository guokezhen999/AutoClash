# 部落冲突官方 API v1 覆盖清单（AutoClash 数据查询）

本清单以 `https://api.clashofclans.com/v1` 为基准，对照 AutoClash 数据查询模块（`autoclash/search/` 与 `autoclash/web/static/search.js`）整理。具体实现以代码现状为准。

---

## 一、已调用并展示的官方接口

| 官方接口 | 客户端方法 | 已使用字段 | 展示位置 |
| :--- | :--- | :--- | :--- |
| `GET /players/{playerTag}` | `get_player` / `get_players` | `tag`, `name`, `expLevel`, `townHallLevel`, `townHallWeaponLevel`, `builderHallLevel`, `clan`(`name`/`tag`/`badgeUrls`), `role`, `warStars`, `trophies`, `bestTrophies`, `legendStatistics.legendTrophies`, `leagueTier`/`league`(`name`/`iconUrls`), `builderBaseTrophies`, `bestBuilderBaseTrophies`, `builderBaseLeague.name`, `donations`, `donationsReceived`, `attackWins`, `defenseWins`, `clanCapitalContributions`, `warPreference`, `labels`, `heroes`(含 `equipment`), `troops`(含 `superTroopIsActive` 与战宠拆分), `spells`, `heroEquipment`, `achievements`(`value`/`target`/`stars`/`village`) | 在线查玩家、玩家分组列表、自定义筛选列、玩家详情弹窗、每日快照与历史趋势 |
| `GET /clans` | `search_clans` | 按 `name` 搜索，使用 `limit` 和 `paging.cursors.after` 分页，展示 `name`、`tag`、`badgeUrls`、`clanLevel`、`members`、`clanPoints`、`location.name`、`type` | 在线查部落名称，点击预览后再按标签查询并入库 |
| `GET /clans/{clanTag}` | `get_clan` / `get_clans` | `tag`, `name`, `clanLevel`, `members`, `warLeague.name`, `clanPoints`, `clanBuilderBasePoints`, `clanCapital`(`capitalHallLevel`/`districts`), `clanCapitalPoints`, `capitalLeague.name`, `warFrequency`, `warWinStreak`, `warWins`, `warLosses`, `warTies`, `location.name`, `type`, `requiredLeagueTier`(`id`/`name`/`iconUrls`), `requiredTrophies`(旧版兼容), `requiredBuilderBaseTrophies`, `requiredTownhallLevel`, `isWarLogPublic`, `description`, `badgeUrls`, `labels`, `memberList` | 在线查部落、关注部落（卡片/表格）、部落详情与成员同步 |
| `GET /clans/{clanTag}/currentwar` | `get_current_war` / `get_current_wars` | `state`, `teamSize`, `attacksPerMember`, `preparationStartTime`, `startTime`, `endTime`, `clan`/`opponent`(`tag`/`name`/`clanLevel`/`badgeUrls`/`attacks`/`stars`/`destructionPercentage`), 双方 `members` 出刀记录（目标位置/名/大本/星数/摧毁率） | 当前部落战弹窗（支持切换我方/对方进攻） |
| `GET /clans/{clanTag}/currentwar/leaguegroup` + `GET /clanwarleagues/wars/{warTag}` | `get_league_group`, `get_league_war`, `_find_cwl_war`, `get_cwl_wars` | 普通战为 `notInWar` 时自动查找当前/最近 1 轮 CWL 单场对战并复用部落战弹窗展示；同步关注部落时拉取全部已生成轮次单场对战落库至 `cwl_wars` | 当前部落战弹窗（联赛模式）、关注部落「历史战绩」联赛月度集合 |
| `GET /clans/{clanTag}/warlog` | `get_war_log` | `endTime`, `result`, `teamSize`, `attacksPerMember`, `clan`/`opponent`(`tag`/`name`/`clanLevel`/`badgeUrls`/`stars`/`destructionPercentage`), `clan.attacks`, `clan.expEarned` | 关注部落「历史战绩」弹窗 |
| `https://api-assets.clashofclans.com/...` | `get_cached_asset` | 部落徽章、联赛图标、标签图标（本地缓存代理 `/api/search/asset`） | 全查询页图标渲染 |

官方 API 不提供玩家名称搜索。在线查询按玩家名称搜索本地 `player_history` 和已保存的 `member_summary`，点击预览才按标签调用 `get_player`。

---

## 二、已拉取/已入库，但前端尚未展示或未提取的数据

### 2.1 后端已实现或已存库，仅缺前端 UI

| 数据项 | 后端位置 | 现状说明 |
| :--- | :--- | :--- |
| 部落每日历史快照趋势 | `schema.py` (`clan_snapshots`), `store.py` (`upsert_clan_data`) | 每次同步部落已自动记录每日快照（等级、人数、各类积分、都城等级、胜负连胜），但「历史趋势」页仅支持玩家趋势 |
| 玩家 API Token 归属验证 | `client.py` (`verify_player_token`), `web/search.py` (`/api/search/verify-token`) | 后端已完成 `POST /players/{tag}/verifytoken` 接口封装，前端无入口 |
| 当前部落战防守与耗时明细 | `normalize.py` (`normalize_war_payload`) | 已解析 `opponent_attacks`, `best_opponent_stars`, `best_opponent_destruction`, `attacks[].duration`, `attacks[].order`，前端已支持切换查看双方 `members` 出刀记录，防守统计与进攻耗时待展示 |
| 历史战绩出刀数与部落经验 | `schema.py` (`war_logs`, `cwl_wars`), `normalize.py` (`normalize_war_log_item`, `normalize_cwl_war_item`) | 已存并在历史战绩弹窗卡片底部渲染（普通战出刀/经验、联赛单场双方出刀） |
| 成就目标值与村庄归属 | `normalize.py` (`achievements`) | 已存 `target` 与 `village`，详情页仅显示 `value` 与星数 |
| 传奇联赛赛季战绩与排位分组元数据 | `normalize.py` (`legend_statistics`, `ranked_league`), `catalog.py` (`LEGEND_STATISTICS_FIELDS`) | 后端已入库 `current_season`/`previous_season`/`best_season`、`previous_builder_base_season`/`best_builder_base_season` 及 `tier_id`/周赛分组标签与赛季 ID，并支持 `legend_statistics.*` 趋势提取；玩家详情已展示 `best_season` 与 `best_builder_base_season`，其余赛季字段与 `ranked_league` 前端待展示 |

### 2.2 已调用的官方接口已返回，但 `normalize.py` 丢弃的字段

- **`GET /players/{playerTag}`**
  - `playerHouse.elements`（部落都城玩家小屋外观：`roof`, `walls`, `ground`, `decoration`）
  - `clan.clanLevel`（玩家所属部落等级）
  - `achievements[].info`、`achievements[].completionInfo`（成就说明与进度文案）
- **`GET /clans/{clanTag}`**
  - `chatLanguage`（部落聊天语言：`id`, `name`, `languageCode`）
  - `isFamilyFriendly`（是否家庭友好部落）
  - `memberList[].previousClanRank`（上次部落内排名，可计算升降）
  - `memberList[].builderBaseTrophies`、`memberList[].builderBaseLeague`、`memberList[].playerHouse`
  - `location.countryCode`、`location.isCountry`
- **`GET /clans/{clanTag}/currentwar/leaguegroup`**
  - `state`、`clans`（同组全部 8 个部落的名单、大本营分布与成员池）；`season` 与 `rounds` 中本部落已生成的全部轮次单场对战已随同步落库到 `cwl_wars`（小组实时总积分榜尚未单独展示）
- **`GET /clans/{clanTag}/currentwar` 与 `GET /clans/{clanTag}/warlog`**
  - `battleModifier`（对战规则修饰符，如 `none` / `hardMode`）

---

## 三、尚未调用的官方 API v1 接口（按实用价值排序）

### 高优先级（与查询页高度契合）

1. **部落都城突袭周末记录**：`GET /clans/{clanTag}/capitalraidseasons`
   - 核心字段：`state`, `startTime`, `endTime`, `capitalTotalLoot`, `raidsCompleted`, `totalAttacks`, `enemyDistrictsDestroyed`, `offensiveReward`, `defensiveReward`
   - 成员明细 `members[]`：`tag`, `name`, `attacks`, `attackLimit`, `bonusAttackLimit`, `capitalResourcesLooted`（适合统计周出刀完成率与未打突袭排查）
   - 详细日志：`attackLog[]`、`defenseLog[]`（每场敌方/我方卫城摧毁进度与出刀明细）
2. **部落搜索的其他条件**：`GET /clans` 已支持名称，尚未接入 `warFrequency`, `locationId`, `minMembers`, `maxMembers`, `minClanPoints`, `minClanLevel`, `labelIds` 等条件。

### 中优先级（拓展查询与监控场景）

3. **全球 / 地区排行榜与历史传奇赛季榜**
   - `GET /locations`（地区列表）、`GET /locations/{locationId}`
   - `GET /locations/{locationId}/rankings/clans`（部落榜）
   - `GET /locations/{locationId}/rankings/players`（玩家榜）
   - `GET /locations/{locationId}/rankings/capitals`（都城榜）
   - `GET /locations/{locationId}/rankings/clans-builder-base`、`GET /locations/{locationId}/rankings/players-builder-base`（夜世界榜）
   - `GET /leagues/{leagueId}/seasons`、`GET /leagues/{leagueId}/seasons/{seasonId}`（传奇历史赛季排行榜）
4. **当前黄金令牌赛季**：`GET /goldpass/seasons/current`
   - 返回当前赛季 `startTime` 与 `endTime`，可用于赛季倒计时或月度统计切分。
5. **排位 / 玩家对战日志类接口**（视官方 API 实际开放状态确认可用性）
   - `GET /players/{playerTag}/battlelog`（近期对战日志）
   - `GET /players/{playerTag}/leaguehistory`（玩家历史联赛记录）
   - `GET /leaguegroup/{leagueGroupTag}/{leagueSeasonId}`（排位联赛分组）

### 低优先级（元数据字典，项目当前主要依赖离线 APK 与 `catalog.py`）

6. 字典与枚举接口：
   - `GET /labels/players`、`GET /labels/clans`
   - `GET /leagues`、`GET /leagues/{leagueId}`
   - `GET /leaguetiers`、`GET /leaguetiers/{leagueTierId}`
   - `GET /warleagues`、`GET /warleagues/{leagueId}`
   - `GET /builderbaseleagues`、`GET /builderbaseleagues/{leagueId}`
   - `GET /capitalleagues`、`GET /capitalleagues/{leagueId}`
   - `GET /clans/{clanTag}/members`（独立成员分页接口；当前 `/clans/{clanTag}` 已含完整 `memberList`）

---

## 四、官方 API 本身不提供的数据边界

以下游戏数据**官方 API v1 未开放**，无法直接拉取：

- 建筑、城墙、陷阱等级及科技/工人升级倒计时
- 实时资源存量（金币、圣水、暗黑重油）、宝石数、矿石、魔法物品库存
- 玩家在线状态与最后上线时间（仅能靠每日快照观察奖杯、胜场、捐兵、都城贡献增量侧面推断活跃度）
- 部落竞赛当期积分（仅能对成就 `Games Champion` 的累计值做每日差值估算）
- 私人对战日志关闭部落的历史战绩与当前部落战明细（返回 `403 accessDenied`）
