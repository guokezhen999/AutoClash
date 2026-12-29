---
name: coc-official-api
description: >-
  核对、规划并扩展 AutoClash「数据查询」模块对部落冲突官方 API v1（api.clashofclans.com/v1）的数据覆盖与字段接入。
  适用于排查查询页已用/未用的官方接口与字段、评估哪些游戏数据可从官方获取、接入都城突袭/CWL 赛况/排行榜/部落趋势等新接口，以及确认官方 API 的能力边界。
---

# 部落冲突官方 API 数据覆盖与扩展指南

用于核对 AutoClash「数据查询」（`/search`）模块已使用的官方数据、识别可补齐的官方接口与字段，并按项目规范接入新数据。

详细的接口覆盖矩阵、已丢弃字段清单、未调用接口优先级及官方边界，见 [references/api-coverage.md](references/api-coverage.md)。

## 代码链路定位

查询模块采用纯标准库直连 `https://api.clashofclans.com/v1`（不依赖 `coc.py`），新增或核对官方数据时按以下顺序检查：

1. **HTTP 请求层**：`autoclash/search/client.py`（`ClashApiClient`，负责请求、鉴权刷新、429 重试、403 私密日志转换、`api-assets.clashofclans.com` 图片本地代理）
2. **字段标准化层**：`autoclash/search/normalize.py`（将官方 JSON 转为内部结构与 `payload` 字段）
3. **持久化与快照层**：`autoclash/search/schema.py`（表结构与 `SCHEMA_VERSION` 迁移）、`autoclash/search/store.py`（`SearchStore`，含 `player_payloads` 去重与快照趋势查询）
4. **编排与批量同步层**：`autoclash/search/sync.py`（`SyncJob`）、`autoclash/search/service.py`（`SearchService`）
5. **词典与图标层**：`autoclash/search/catalog.py`（表头字段定义、中文化映射、`res/apk/icons/` 与旧版静态图标解析）
6. **Web 路由与前端层**：`autoclash/web/search.py`（`/api/search/*`）、`autoclash/web/static/search.html`、`autoclash/web/static/search.js`、`autoclash/web/static/search_charts.js`

## 核对覆盖度的工作流

当用户询问“当前用了哪些官方数据 / 还缺哪些 / 某数据能否从官方拿”时：

1. 先读取 [references/api-coverage.md](references/api-coverage.md) 了解完整基线与官方 API v1 边界。
2. 对照仓库当前代码确认基线是否有新增改动：
   - 在 `autoclash/search/client.py` 检查所有 `_request(` 路径，确认当前实际调用的官方端点。
   - 在 `autoclash/search/normalize.py` 检查各 `normalize_*` 函数，核对哪些官方字段被保留或丢弃。
   - 在 `autoclash/web/search.py` 与 `autoclash/web/static/search.js` 对照“后端已实现/已入库”与“前端已渲染”的差异。
3. 按以下四类清晰汇总输出：
   - **已接入并在前端展示的官方接口与字段**
   - **后端已拉取/已入库但前端未展示的数据**（最低改造成本）
   - **尚未调用的官方接口**（按对查询页的实用价值排序）
   - **官方 API 本身不开放的数据边界**（避免误判为漏接）

## 接入新官方数据的实施步骤

根据改动范围选择最小路径：

### 情况 A：数据已入库或已标准化，仅缺前端展示
- 例：`clan_snapshots` 部落趋势、`war` 防守/耗时/敌方出刀、`war_logs` 的 `attacks`/`exp_earned`、`/api/search/verify-token`。
- 直接在 `autoclash/search/store.py` / `service.py` / `web/search.py` 补查询接口（如需要），再在 `search.html` 与 `search.js` 渲染。

### 情况 B：补提已调用接口的额外字段
- 例：`/players/{tag}` 的 `legendStatistics` 赛季详情、`/clans/{tag}` 的 `chatLanguage` / `isFamilyFriendly`、`currentwar` 的 `battleModifier`。
- **优先存入 `payload`**（`player_payloads` 或 `clans.payload_json`），无需变更 SQLite 表结构；前端通过 `player.payload.*` / `clan.payload.*` 读取，若需进入表格筛选列或趋势图，同步更新 `catalog.py` 与 `normalize.extract_metric_value`。
- 只有需要 SQL 索引、过滤或独立列存储时，才修改 `schema.py` 并递增 `SCHEMA_VERSION` 编写原子迁移。

### 情况 C：新增未调用的官方接口
- 例：`GET /clans/{tag}/capitalraidseasons`（都城突袭周末）、`GET /clans`（条件搜部落）、`GET /locations/{id}/rankings/*`（排行榜）。
- 按顺序修改：
  1. `client.py` 新增请求方法（标签一律先 `normalize_tag` 再 `urllib.parse.quote`；分页参数用 `limit`/`before`/`after`；私密日志或无数据时妥善处理 `ClashPrivateLogError` / `ClashNotFoundError`）。
  2. `normalize.py` 新增标准化函数（时间戳统一用 `parse_coc_time` 转 ISO-8601 UTC）。
  3. 需要持久化时更新 `schema.py`（递增 `SCHEMA_VERSION` 与升级逻辑）、`store.py` 与 `sync.py`。
  4. `service.py` 与 `web/search.py` 暴露 API（请求体继承 `_Strict`）。
  5. `catalog.py`（如需字段定义/翻译/图标；新增游戏素材图标可配合 `extract-coc-icons` skill）与 `search.html` / `search.js` 接入 UI。

## 关键约束与注意事项

- **私密对战日志**：官方 API 对关闭公开日志的部落返回 `403` + `reason: "accessDenied"`，`client.py` 会将其映射为 `ClashPrivateLogError`，不可误当作凭证失效（`ClashAuthError`）。
- **CWL 轮次查询**：`leaguegroup` 的 `warTags` 中 `#0` 表示该场次尚未生成，必须跳过。
- **图片代理白名单**：`/api/search/asset` 仅允许代理 `https://api-assets.clashofclans.com`，不要绕过此校验。
- **新补数据后更新基线**：完成新接口或新字段接入后，顺手同步更新 [references/api-coverage.md](references/api-coverage.md)，保持文档与代码一致。

## 验证

所有搜索模块改动均应通过离线单元测试（不发起真实外网请求）：

```sh
python3 -m unittest tests/test_clash_sync.py tests/test_clash_routes.py
```

若修改了前端 `search.js`，同步检查语法与对应弹窗/表格交互。
