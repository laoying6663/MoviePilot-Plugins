# AVHelper 刮削整理核心设计方案

- 版本：v1.3.0（阶段 0 设计基线）
- 日期：2027-01-02
- 插件：`plugins.v3/avhelperselfuse`（AV 资源助手（自用版），插件 ID `AVHelperSelfUse`）
- 增补：v1.5.0（第 8 节，MoviePilot 目录绑定与 JavDB 媒体源集成）

## 0. 目标、范围与干净室声明

本方案为 AVHelper 自用版新增独立的「刮削核心」，提供番号元数据聚合、Emby/Jellyfin 兼容落盘与本地下载整理能力，分三个阶段交付：

1. 阶段 1：多源刮削、缓存、源健康统计、失败降级与后端 API；
2. 阶段 2：NFO、2:3 封面裁切、中文角标、extrafanart 剧照与落盘安全；
3. 阶段 3：持久化整理队列、完成判定、模板/分流、硬链接/复制/移动、恢复及与现有洗版/字幕的边界。

不在本期范围：115 网盘、替换去重、字幕校轴、AI 翻译、TG 控制、批量离线；前端页面因构建机缺少 Node ≥ 20 暂不重写，先交付后端、配置 API 与状态 API，后续再补 Vue 页面，绝不手改 `frontend/dist`。

### 干净室约束

- 不查看、不复制、不引用「番号刮削助手 JavOrganizer」的源码、注释、界面、字体或数据结构实现；此前评估时的临时克隆若存在应仅按目录名确认并删除，本方案落地前已检查常见临时/下载/桌面/仓库目录，未发现该目录。
- 仅依据公开站点/API（R18.dev、DMM/FANZA、JavBus，以及 AVHelper 自身已有的 JavDB 链路）、Emby/Jellyfin 通用本地 NFO/图片约定、MoviePilot 插件开发惯例和 AVHelper 现有代码独立实现。
- 字体仅使用可核实的 OFL 开源字体；落盘时若字体缺失或不可用，跳过文字角标并在结果中标记 `badge_skipped`，不伪造角标。

## 1. 模块划分

新增独立子包 `plugins.v3/avhelperselfuse/scraper/`，不侵入现有抓取/下载主链路：

| 阶段 | 模块 | 职责 |
| --- | --- | --- |
| 1 | `scraper/numbers.py` | 番号规范化、严格同号校验、版本/中字标签提取 |
| 1 | `scraper/models.py` | 统一元数据字段、空值处理、字段级合并、结果脱敏 |
| 1 | `scraper/config.py` | 刮削默认配置、白名单校验、数值夹取 |
| 1 | `scraper/http.py` | 安全 URL 校验、代理、限流/冷却、超时/大小限制、响应封装 |
| 1 | `scraper/sources.py` | R18.dev、JavBus、DMM/FANZA 适配器，以及现有 JavDB 结果映射 |
| 1 | `scraper/repository.py` | 源缓存、聚合缓存、源健康统计的 SQLite 读写 |
| 1 | `scraper/aggregator.py` | 多源调度、失败降级、缓存、字段合并与状态汇总 |
| 1 | `scraper/service.py` | 面向插件的门面：设置、刮削、状态/自检、后续落盘与整理入口 |
| 2 | `scraper/writer.py` | NFO 生成/校验、封面裁切与角标、extrafanart 原子写入 |
| 2 | `scraper/fonts.py` + `resources/fonts/` | OFL 字体解析与许可记录；缺字体则跳过文字角标 |
| 3 | `scraper/detect.py` | 下载完成/稳定性判定、临时文件与未完成目录隔离 |
| 3 | `scraper/planner.py` | 命名模板、分流规则、目标路径校验与冲突策略 |
| 3 | `scraper/organizer.py` | 持久化队列、原子领取/恢复、硬链接/复制/移动、台账与钩子 |

所有新模块均可在无 MoviePilot 宿主环境下独立加载测试；网络、JavDB 调用、时钟、文件系统操作均可注入。

## 2. 数据模型

新增表使用 `scrape_` / `organize_` 前缀，不改动现有 `meta`、`media_item`、`site_snapshot` 等历史表。

### 2.1 阶段 1 表

`scrape_source_cache`：单源快照缓存。

| 列 | 说明 |
| --- | --- |
| `cache_key` PK | `source:规范化番号` |
| `source` / `number_key` | 来源名、规范化番号 |
| `payload_json` | 规范化后的单源记录（不含凭据） |
| `fetched_at` / `expires_at` | Unix 秒；仅缓存成功结果，失败/无结果不入正缓存 |

`scrape_health`：每源健康统计（UPSERT，持久化）。

| 列 | 说明 |
| --- | --- |
| `source` PK | 来源名 |
| `success_count` / `empty_count` / `error_count` / `blocked_count` | 成功、无结果、请求失败、被拦/限流计数 |
| `consecutive_failures` | 连续网络/被拦失败次数，成功或无结果时清零 |
| `last_status` | `ok / not_found / blocked / rate_limited / error / skipped` |
| `last_http_status` / `last_latency_ms` / `last_error` | 最近一次状态，错误文本经过脱敏与长度限制 |
| `last_success_at` / `last_failure_at` / `last_empty_at` | 最近时间 |
| `cooldown_until` / `updated_at` | 冷却截止与更新时间 |

`scrape_meta_cache`：聚合结果缓存。

| 列 | 说明 |
| --- | --- |
| `number_key` PK | 规范化番号 |
| `number` | 展示番号 |
| `payload_json` / `field_sources_json` | 聚合元数据、字段来源 |
| `source_status_json` | 本次各源状态（ok/not_found/error/skipped/cached 等） |
| `fetched_at` / `expires_at` | 缓存时间与过期时间 |

### 2.2 阶段 3 表

`organize_job`：持久化整理队列。

- `id` PK、`number_key`、`number`、`source_path`、`source_identity_json`（`st_dev/st_ino/st_size/st_mtime_ns`）、`target_dir`、`target_path`；
- `state`：`queued / waiting / ready / running / done / failed / skipped / canceled`；
- `reason`、`attempts`、`lease_until`、`next_retry_at`、`mode`（hardlink/copy/move）、`config_snapshot_json`、`result_json`、`created_at`、`updated_at`、`finished_at`；
- 恢复：租约过期的 `running` 任务重新入队；已存在目标与台账时走幂等续作。

`organize_ledger`：文件归属与幂等台账。

- `id` PK、`number_key`、`source_path`、`source_inode_key`、`target_dir`、`video_path`、`nfo_path`、`poster_path`、`extrafanart_dir`、`mode`、`state`、`created_at`、`updated_at`；
- 仅用于识别「本插件写入的文件」与冲突判定；绝不把台账当作任意路径删除授权。

## 3. 阶段 1：多源刮削设计

### 3.1 来源与优先级

默认来源顺序：`javdb → r18 → javbus → dmm`，可在设置中调整与单独启停。

- **JavDB**：复用插件现有 `JavdbClient.detail(number)`（含登录态、代理、冷却与官网回退），只做字段映射，不走新的 HTTP 栈。
- **R18.dev**：公开 JSON 接口，先 `dvd_id=<番号>` 取 `content_id`，再 `combined=<content_id>` 取详情；解析 `title_ja/title_en`、演员、分类、片商/厂牌、系列、导演、发行日期、时长、封面、`gallery` 剧照与预告片。
- **JavBus**：公开 HTML 详情页；解析标题、封面、信息栏、分类标签、演员、样图；Cloudflare/年龄墙识别为 `blocked`，404 或明确未找到识别为 `not_found`。
- **DMM/FANZA**：公开商品页（`cid` 由番号转换，不发送 Cookie/登录凭据）；优先解析 JSON-LD `Movie`，辅以页面标题/信息栏/样图 URL 模式；遇到年龄确认页按 `blocked` 降级，无对应 cid 或 FC2 等不适用编号记为 `skipped/unsupported_number`。

每个适配器只返回统一结构，并携带自身声称的番号；聚合器用 `numbers.key()` 做严格同号比对，不同号记为 `mismatch` 错误，不写缓存、不参与合并。

### 3.2 统一元数据字段

- 编号：`number`（展示用规范番号）、`key`（规范化键）；
- 标题：`title`、`title_zh`、`title_ja`、`title_en`；
- 简介：`plot`、`plot_zh`、`plot_ja`；
- 人员/归属：`actors[]`、`studio`、`label`、`series`、`director`；
- 发行：`release_date`（YYYY-MM-DD）、`runtime_min`；
- 分类：`tags[]`；
- 媒体：`cover`、`stills[]`、`trailer_url`、`source_url`；
- 溯源：`field_sources`（字段 → 来源名）、`sources[]`（各源状态）、`fetched_at`。

标量字段按来源优先级取第一个非空值；`actors`、`stills` 取优先级最高的非空列表；`tags` 按优先级并集去重；`plot` 缺失时允许由来源摘要补位，但绝不把标题冒充简介。所有字符串去 HTML、折叠空白、限制长度；列表限制数量。

### 3.3 缓存、健康与降级

- 聚合缓存默认 12 小时；单源正缓存默认 7 天；`fresh=1` 跳过聚合与单源缓存重新抓取。
- 请求结果四分类：`ok`、`not_found`、`blocked/rate_limited`、`error`。只有 `ok` 进入单源缓存；`not_found` 只记健康统计；`error` 绝不污染缓存。
- 每次调用更新 `scrape_health`；`blocked/rate_limited` 触发源冷却（默认 6 小时）并写入现有 `RateLimiter.note_blocked(host)`，冷却期间直接 `skipped`，不发起请求。
- 部分源失败：返回已成功源合并结果，`partial: true` 与各源状态一并返回。
- 全部源失败/跳过：若存在过期聚合缓存则返回 `stale: true` 的旧结果并附错误；没有旧缓存则返回失败。
- 请求防频控：统一走 `HttpClient`，先做安全 URL 校验，再经过现有 `RateLimiter` 的全局节流与每 host 最小间隔；超时、响应大小上限、重定向最终主机校验均在此处完成。
- 日志只记来源、番号、状态码、耗时与脱敏错误摘要；代理凭据、Cookie、查询串密钥一律不进入日志、缓存或 API 返回。

### 3.4 刮削配置项（API 存储于 `kv:scrape_settings`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `enabled` | `true` | 允许响应手动刮削 API；不自动发起后台网络请求 |
| `sources` | `["javdb","r18","javbus","dmm"]` | 启用的来源与字段优先级（顺序即优先级） |
| `cache_ttl_hours` | `12` | 聚合缓存时长（1–720） |
| `source_cache_ttl_days` | `7` | 单源正缓存时长（1–90） |
| `request_timeout_seconds` | `15` | 单次 HTTP 超时（3–60） |
| `min_interval_seconds` | `2.0` | 每 host 最小请求间隔（0.2–60） |
| `block_cooldown_hours` | `6` | 被拦/限流后的源冷却（1–168） |
| `max_stills` | `20` | 剧照最多保留数量（1–100） |
| `output_dir` | `""` | 阶段 2 手动落盘允许目录；空 = 禁用 API 写盘 |
| `poster_anchor` | `"smart"` | 封面裁切锚点：`smart / center / right / left`；smart 对宽幅包装图取右侧正面，其余居中（v1.3.2 增补） |
| `badge_enabled` | `true` | 是否允许绘制中文字幕角标；字体缺失时始终只跳过文字角标（v1.3.2 增补） |

## 4. 阶段 2：落盘设计

### 4.1 NFO

- 生成 Emby/Jellyfin 可识别的通用 movie NFO：`<movie>` 根，含 `<title>`、`<originaltitle>`、`<sorttitle>`、`<plot>`、`<outline>`、`<actor><name>`、`<studio>`、`<label>`、`<series>`、`<director>`、`<premiered>`、`<releasedate>`、`<runtime>`、`<genre>`、`<tag>`、`<art>`/`<thumb aspect="poster">` 等；XML 由标准库安全构造并转义，不拼接原始 HTML。
- 日期统一为 Emby 接受的 `YYYY-MM-DD`（`releasedate` 同日）；时长以分钟写入 `<runtime>`；空字段不写空标签。
- 写入采用同目录临时文件 + `os.replace`，UTF-8、XML 声明、声明版本号；写出后可重新解析校验，失败不留下半截文件。
- 文件归属记录于台账；目标已有非本插件拥有的 NFO 时默认跳过并报告冲突。

### 4.2 封面与中文角标

- 封面下载走同一安全 URL/代理/限流/大小上限链路，仅允许 https 公网图片主机；拒绝私网/本机地址与非法重定向。
- 使用 Pillow 居中（或配置锚点）裁切为严格 2:3，默认输出 1000×1500 JPEG（quality 92，RGB）。
- 中文字幕判定：版本/元数据标签含 `中字`/`中文字幕`/`is_zh_sub` 或文件名含中字版本标记；命中时在左上角绘制深色半透明圆角底 + 白色「中字」文字。
- 字体只用 OFL 许可字体（优先 Noto Sans CJK / 思源黑体 OFL 版本或同许可像素字体），随附来源与 license；字体不可用时仍输出 2:3 封面，但不画文字，结果标记 `badge_skipped: true` 并在状态/返回值说明原因。
- 输出 `poster.jpg`（2:3）；另可按配置输出 `<video_stem>-poster.jpg` 以兼容按文件名识别封面的刮削器，二者内容一致。

### 4.3 剧照

- 将 `stills` 去重、限数量后下载并统一转为 JPEG，写入 `<movie_dir>/extrafanart/fanart1.jpg` …；单张失败不阻断其余，记录 `stills_failed`；全部失败仍保留 NFO/封面结果并给出警告。
- 剧照与封面同样原子写、可重跑幂等：已存在且属于本插件台账的文件可覆盖，非本插件文件默认跳过。

## 5. 阶段 3：本地整理设计

### 5.1 模板与分流

- 目录模板默认 `{number} {title}`，文件模板默认 `{number} {title}`；支持 `{number}`、`{title}`、`{year}`、`{date}`、`{studio}`、`{series}`、`{actors}`、`{tags}`、`{version}`。
- 模板必须包含 `{number}`，渲染后再次校验包含规范化番号；过滤 `<>:"/\|?*`、控制字符、首尾点/空格、Windows 保留名；限制单段长度，避免路径穿越。
- 分流规则按顺序匹配特征（`zhsub`、`uncensored`、`resolution`、`codec`、`tags_any`、`size_min/max` 等），追加相对子目录；子目录禁止绝对路径与 `..`，最终目标必须位于配置的整理库根内。
- 未命中规则进入默认目录；规则可关闭或留空。

### 5.2 文件操作模式

- 默认 `hardlink`（保做种）：`os.link` 原子创建硬链接；目标已存在时按身份判定是否同一文件。
- 可选 `copy`：临时文件写完后 `os.replace`，保留源文件。
- 可选 `move`：默认关闭，配置中必须显式开启；同盘 `os.replace`，跨盘不做静默移动。
- 跨盘硬链接失败（`EXDEV`）默认失败并记录 `cross_device`，不会自动退化为移动；仅当明确设置 `cross_device_policy=copy` 或 `move`（且 move 开关开启）才执行对应策略。
- 任何模式都不默认删除源文件；`delete_source` 不提供或默认关闭。整理器不删除库中旧文件、不删除字幕文件、不覆盖非本插件拥有的目标文件（冲突默认 `skip`，可显式设 `fail`）。
- 目标冲突：同源身份已存在则视为已完成；不同文件内容则停在 `failed/skipped` 冲突状态，等待人工处理，绝不覆盖。

### 5.3 下载完成判定（不只看 mtime）

一个候选文件必须同时满足：

1. 位于配置的下载/收件根目录内，且在隔离的未完成目录之外；
2. 文件名/扩展名不含临时/未完成标记（`.part`、`.!qB`、`.downloading`、`.aria2`、`.crdownload`、`.tmp`、`~`、`.!ut` 等）；
3. 只读打开成功、大小 > 0，且不在写入中的文件；
4. 连续两次扫描（间隔达到 `settle_seconds`，默认 60 秒）大小与修改时间/文件标识不变（稳定性判定，不把 mtime 当唯一证据）；
5. 若存在下载器/任务完成信号，则还要满足宽限期（默认 60 秒）已过；任务仍处于活动状态或路径不一致时继续等待；
6. 通过同号解析与版本标签提取，且目标不在排除目录（字幕、样片、NFO、图片等）。

位于 `incomplete_dir` 或在临时后缀的文件只记录为隔离/等待，绝不送入整理；素材不足时状态为 `waiting` 并给出具体原因，下轮自动重试。

### 5.4 队列、worker 与恢复

- 任务落 `organize_job`，同一 `number_key + source_path 真实路径` 去重；手动扫描/入队或下载完成钩子写入。
- 状态流转：`queued → waiting/ready → running → done|failed|skipped|canceled`；条件更新领取（`UPDATE ... WHERE state=...`）防并发重复处理。
- 硬链接/复制顺序：先校验并解析元数据 → 在台账记录目标与 `placing` 意图 → 原子放置视频并记录视频身份（`video_placed`） → 写 NFO/封面/剧照 → 更新台账与队列 `done`；任一步失败按策略重试或停住，源文件保留（显式移动除外），临时文件不残留。若元数据阶段失败，重试时凭台账视频身份识别「视频已就位」，跳过搬运直接补写元数据。
- 移动顺序（显式 `mode=move` 且 `move_enabled=true`）：先记录意图 → 同盘用「硬链接到目标 + 台账记 `copying` + 删除源」两阶段完成，跨盘按显式 `cross_device_policy` 复制目标后先按台账记录目标身份再删源；若中途崩溃，恢复时凭 `source_identity`/`video_identity` 识别「已移动但元数据未完成」或「目标已复制、源待删除」并续作，不重复搬运；若目标已有未知文件或身份无法核实则停在冲突，不删除源、不覆盖目标。
- 启动/定时恢复：清理过期的 `running` 租约回到队列；重试有上限并退避；已完成任务可通过台账幂等识别，不重复写文件。
- 插件 `get_service()` 增加周期性整理任务处理已入队项（不改变现有订阅/队列/缓存任务）；`auto_from_downloads` 默认关闭，开启后由完成钩子入队。

### 5.5 与现有洗版/字幕补全的边界

- **与洗版**：整理器不删除任何媒体库文件；`_flush_done` 中先执行现有 `_wash_after_done`，再调用整理钩子；凡带 `wash_mode=merge/replace` 的下载条目默认跳过自动整理（记明原因），避免与洗版旧文件快照/删除路径交叉。手动整理也不得指向洗版快照中的旧文件。
- **与字幕补全**：整理器不搜索、不写入、不删除、不覆盖字幕文件（`.srt/.ass/.ssa/.vtt/.sup/.sub` 等）；现有字幕自动补全仍按 Emby 收录后的目标文件处理，已有字幕时自然跳过，所以不会重复下载，也不会被整理器删改。
- **与 Emby**：整理完成后仅调用现有 `EmbyClient.refresh_library()`（尽力而为），不直接写 Emby 数据库；索引刷新与字幕补全后续流程保持原职责。
- **重复处理**：已登记在 `organize_ledger` 的目标文件不再入队；下载根与整理库根不允许相同或互相嵌套；已在整理库内、已由 AVHelper 台账标为完成的源路径不重复整理。

### 5.6 整理配置项（API 存储于 `kv:organize_settings`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `enabled` | `true` | 是否处理已入队整理任务 |
| `auto_from_downloads` | `false` | 下载完成钩子自动入队 |
| `incoming_dirs` | `[]` | 允许扫描/整理的收件目录（绝对路径） |
| `incomplete_dirs` | `[]` | 未完成隔离目录（其内永不整理） |
| `library_dir` | `""` | 整理目标根（绝对路径，不能与收件目录重叠） |
| `folder_template` | `{number} {title}` | 目录模板（必须含 `{number}`） |
| `file_template` | `{number} {title}` | 文件模板（必须含 `{number}`） |
| `mode` | `hardlink` | `hardlink / copy / move` |
| `move_enabled` | `false` | 移动模式总开关（`mode=move` 必须同时为 true） |
| `cross_device_policy` | `fail` | `fail / copy / move`（move 需 `move_enabled`） |
| `conflict_policy` | `skip` | `skip / fail`，绝不覆盖未知文件 |
| `settle_seconds` | `60` | 两次稳定性检查间隔（≥1） |
| `grace_seconds` | `60` | 任务完成后的等待时间 |
| `routing_rules` | `[]` | 按特征分流规则数组 |
| `write_nfo` / `write_poster` / `write_extrafanart` | `true` | 落盘开关 |
| `scan_interval_minutes` | `10` | 后台处理/恢复周期说明值（实际调度由插件服务注册） |
| `max_attempts` | `3` | 失败重试上限 |

## 6. 与现有 store / tasks / emby 的衔接

- **Store**：在 `Store._bootstrap()` 无条件执行新增的 `_SCHEMA_SCRAPER`（全部 `IF NOT EXISTS`，不改既有表结构、不推进旧迁移版本号），保证老库与新库自愈；读写函数集中在 `scraper/repository.py`，通过 `Store` 的连接/锁原语复用 WAL 与重试。
- **API**：`AVHelperSelfUse._routes()` 增加 `/scrape/settings`、`/scrape/meta`、`/scrape/status`、`/scrape/source/test`；阶段 2 增加 `/scrape/write`、`/scrape/preview`；阶段 3 增加 `/organize/settings`、`/organize/status`、`/organize/scan`、`/organize/run`、`/organize/cancel`。全部要求 `bear` 鉴权，沿用统一响应出口。
- **ScraperService**：插件懒加载门面，注入 `Store`、现有 `RateLimiter`、插件 `proxy`、`JavdbClient.detail` 回调、现有 `EmbyClient.refresh_library` 回调。`init_plugin()` 重置门面；不改变现有 UI 数据契约。
- **tasks**：`_flush_done()` 保留现有洗版与字幕调用顺序，在洗版后调用可选 `plugin.schedule_organize(entry)`；未开启自动整理或无权限时静默跳过，绝不阻塞或改变下载台账/队列结果。新增定时服务 `organize_worker` 处理持久化队列。
- **emby**：只复用现有 `EmbyClient.refresh_library()`；番号口径与现有 `emby.canon_key()` 对齐（由 `numbers.py` 实现同一规范：大写字母数字、去数字段前导零、版本后缀剥离），并以严格同号校验兜底。
- **配置表单**：由于 Vue 联邦设置台需要重新构建，当前阶段以 `/scrape/settings`、`/organize/settings` API 驱动并持久化到现有 `kv`；不手改 `frontend/dist`。Node ≥ 20 就绪后再补设置页与状态页组件。

## 7. 风险点与应对

1. **公开站点结构/风控变化**：适配器解析有容错与状态分类，单源失败只降级不污染缓存；单元测试使用合成 fixture，不依赖高频真实请求；低频连通性验证只做单次。
2. **干净室合规**：不引入外部项目代码/数据/字体；所有新文件带来源说明，字体附 OFL 许可文件。
3. **凭据泄露**：新的 URL/错误/日志统一脱敏；代理仅从既有插件配置读取，不接受 API 传入密钥；JavDB 登录态完全复用现有链路，不复制凭据。
4. **SSRF/路径穿越**：HTTP 仅 https 公网 URL + 来源域名白名单 + 重定向主机校验；文件操作根目录白名单、拒绝 `..`/符号链接/系统目录，目标必须位于配置根内。
5. **误删/覆盖源文件**：默认硬链接、复制/移动显式开启，永不默认删除源文件；冲突不覆盖；整理器不触碰字幕与洗版旧文件。
6. **中断恢复**：队列/台账先写意图再执行，租约恢复 + 幂等识别；移动崩溃后按台账续作，不重复搬运。
7. **跨盘与 Windows/Unix 差异**：显式 `EXDEV` 分支，不做静默降级；文件名按双平台非法字符清理；单测覆盖跨盘策略、冲突和并发。
8. **无 Node 环境**：本期不改前端源码/产物，后端 API 先具备可测试、可驱动能力，并如实汇报未交付的界面部分。

## 8. v1.5.0：MoviePilot 目录与媒体源集成

本节记录 v1.5.0 复用 MoviePilot「存储与目录」与媒体识别体系的做法、依据与限制。

### 8.1 官方能力与宿主内部接口

- **媒体源注册**：官方插件契约 `get_media_source()` 要求每项至少包含 `name`、`media_source`、`media_types`；宿主 `PluginProjection` 原样保留 mapping。插件注册 `{"name":"JAVDB","media_source":"javdb","media_types":["电影"]}`。
- **媒体模块钩子**：宿主模块契约登记了 `recognize_media`、`search_medias`、`metadata_nfo`、`metadata_img` 以及 `async_*` 别名；`get_module()` 返回「方法名 → 可调用对象」字典，同步与异步名称都需注册。插件已注册六个钩子，并只在来源为 `javdb` 时响应。
- **目录配置读取**：MoviePilot 当前未在插件 SDK 暴露目录配置读取接口，插件通过宿主内部模块只读读取 `SystemConfigOper().get(SystemConfigKey.Directories)`，失败时回退 `DirectoryHelper.get_dirs()`；两者都不可用时返回空表。此时自动匹配与关闭模式沿用已有手填路径；显式绑定无法解析时，下载与整理明确报错（下载抛 `BindingError`、整理返回 `mp_directory_invalid`），只有开启高级覆盖且相应旧路径可用时才继续。该读取依赖宿主内部模块，MoviePilot 升级可能变化，插件已做异常回退，但不视为稳定公开 SDK。
- **存储实例边界**：官方存储文档要求仅处理本机文件的插件明确检查 `storage == 'local'`；插件对非本地存储目录返回 `non_local_storage` 错误，不执行文件操作。
- **插件文件同步**：宿主更新插件时递归调用 `__get_file_list(f"{pid}/{directory_name}")`，内部对整段路径执行 `pid.lower()`，因此所有**目录名**必须小写（曾因 `resources/fonts/LICENSES` 目录 404 导致更新失败）；文件按 GitHub 列表返回的实际路径直接下载。为满足插件包内路径全小写要求，`plugins.v3/avhelperselfuse/` 下所有目录与可改名文件（含前端源码 `.vue`/`.ts`、`license`、`notice.md`、字体许可文件与 `frontend/dist/assets` 资源）均已改为小写并同步导入/文档引用；仅保留两个宿主硬编码文件名例外：插件根 `README.md`（宿主市场探测 `{directory}/{pid.lower()}/README.md`）与联邦入口 `remoteEntry.js`（宿主固定入口名，含大写 `E`），改名会导致宿主探测 404 或联邦入口加载失败。

### 8.2 做不到或受宿主限制的项

- **通用自动识别默认主源不能由插件切换**：宿主 `MediaChain` 的视频主识别源为 TheMovieDb，`RECOGNIZE_PLUGIN_FIRST`（「优先使用插件识别」）只决定插件辅助识别与内置识别的先后；`NameRecognize` 事件用于标题修正，不会直接把主识别源切到 JavDB。通用识别要命中 JavDB，需请求显式指定 `media_source=javdb`，或宿主来源配置包含 `javdb`。替代方案：插件内手动刮削、整理与下载使用自有 JavDB 链路，不依赖该开关。
- **插件不写 MoviePilot 配置**：目录绑定只保存在插件 kv（`global_rule`）与整理设置里，不修改宿主目录配置或整理方式。
- **不使用宿主整理接口**：官方 `docs/storage-instances.md` 明确 `plan_transfer/execute_transfer_plan` 是宿主内部计划边界，不是新增插件模块端口；官方插件技能也未提供“注册整理钩子”的公开模块契约。替代方案是插件自带整理队列（`scraper/organizer.py`）执行硬链接/复制/移动，只按所选 MP 目录推导目标根目录，安全默认（硬链接、禁止移动、跨盘失败不降级）由插件自行保证。
- **钩子注册测试的边界**：单测用 AST 核对 `get_module()` 六项注册与实际方法名一致、`get_media_source()` 声明 `javdb`，不能证明宿主实际分发成功；真实宿主联调未做。
- **未在真实宿主联调**：当前验证为离线/注入式单测、前端构建与静态预览页截图，未连接真实 MoviePilot 实例验证目录读取、媒体源钩子分发、图片回源、下载投递与硬链接整理；宿主内部接口随版本变化的兼容性需实机确认。
