# AV 资源助手（自用版）

当前版本：v1.6.0，插件 ID：`AVHelperSelfUse`。

在 MoviePilot v3 中按演员或番号找片，比较各站版本，查找字幕，跟踪订阅、下载和入库进度。

> 本插件复制自 [ssmengyan/MoviePilot-Plugins-AV](https://github.com/ssmengyan/MoviePilot-Plugins-AV) 的 `plugins.v3/avhelper`（v1.2.7），原作者 **ssmengyan**，遵循 **GNU GPL v3.0**（许可证全文见同目录 [LICENSE](./license)）。自用版由 laoying6663 维护，修改日期：2027-01-03：显示名改为「AV 资源助手（自用版）」，作者署名自用版维护者在前、原作者在后，同步索引与文档；v1.2.9 新增老师（NicePT）与 PT时间（PTTime）站点适配器；v1.3.0 起在本仓库干净室自研刮削整理核心，v1.3.4 将字体许可目录改为小写 `licenses` 以修复 MoviePilot 在线更新时报「插件源码目录不存在」的问题，v1.4.0 插件 ID 改为 `AVHelperSelfUse` 以独立统计下载量与评分并自动迁移旧 `AVHelper` 配置与数据，v1.5.0 起复用 MoviePilot「存储与目录」绑定下载与硬链接整理目录并注册 JavDB 媒体源，v1.6.0 新增下载标签（默认 `AV`）与主界面左侧导航栏入口，设计基线见 [刮削整理核心设计方案](../../docs/AVHelper-刮削整理核心设计方案.md)，其余功能在上游 v1.2.7 基础上继续改进。演员映射数据来自 [amane](https://github.com/sqzw-x/amane)，详见[第三方数据声明](resources/notice.md)。

## 安装

需要 **MoviePilot v3（3.1.0 或更高版本）**。在「设置 → 插件」中，将以下地址添加到第三方插件仓库。

```text
https://github.com/laoying6663/MoviePilot-Plugins
```

保存后刷新插件市场，搜索 **AV 资源助手（自用版）**，安装并启用。后续可在插件管理页直接更新。

本插件使用独立插件 ID `AVHelperSelfUse`，与上游 `AVHelper` 分开统计下载量与评分，不再共用插件 ID 或互相覆盖。从旧自用版 ID `AVHelper` 升级时，请先停用或卸载旧插件，再安装并启用本插件；首次启动会自动迁移旧配置与默认数据目录（`/config/plugins/AVHelper` → `/config/plugins/AVHelperSelfUse`），之后请在配置页核对设置。

## 第一次使用

打开 **发现榜单 → 连接检查**。榜单加载失败时，这个面板会自动展开。**只想看榜单，可以先跳过下载和媒体库设置。**

| 检查项 | 如何设置 |
| --- | --- |
| 看榜单 | 如需登录，进入「打开设置 → 常规 → 登录 JavDB」，选择「官网验证码」。登录后点击「检测登录态」，再回到榜单重试。 |
| 选种下载 | 在 MoviePilot 中启用站点和下载器。回到插件，点击「站点设置 → 选择站点」，再到「下载规则」确认下载器、保存目录、分类和下载标签，保存修改。 |
| 入库核对 | 点击「媒体库设置」，填写 Emby 或 Jellyfin 的地址和 API 密钥。**先保存，再点击「读取媒体库」**，勾选目标库后再次保存。 |

手机上，点搜索框下方的栏目名称即可切换页面，右侧是「打开设置」。

主界面左侧导航栏的「发现」分组新增「AV 资源助手」入口（与「联合搜索」同组），点击可直接打开插件全页；插件详情页入口仍保留。该入口使用 MoviePilot 官方侧栏导航 API（`get_sidebar_nav` + 前端联邦 `./AppPage`，见 MoviePilot-Plugins 官方 FAQ《如何将插件页面注册到主界面左侧导航栏?》），需要宿主支持插件侧栏全页；旧宿主、插件停用或当前账号无「发现」菜单权限时不显示，不影响从「设置 → 插件」打开。

## 常用操作

- **逛榜单和新发布**　「发现榜单」可切换日榜、周榜和月榜，勾选「隐藏已看/在库」可跳过已有记录的影片。在「PT 广场」可按站点浏览最新发布；老师（NicePT）与 PT时间（PTTime）的 9kg 资源使用站点 Cookie 专用适配器读取，沿用插件原有站点限流与防频控。
- **按演员找片**　在「站点搜索 → 海报搜索」选择一个站点，输入演员全名、部分姓名或关键词。相同番号的版本会合并到一张海报，可按有码、无码、AI 破解、中字、4K、免费促销和入库状态筛选。老师和 PT时间需在 MoviePilot 站点管理中配置好 Cookie 与 UA（如站点要求）。
- **跨站比较版本**　已知番号时，在「站点搜索 → 单片选种」比较各站的版本、大小和做种数。
- **订阅新片**　在影片详情订阅番号，或在演员页订阅新片。进入「订阅」修改单条规则时，可用历史候选对比修改前后的匹配结果。
- **指定版本**　在「设置 → 下载规则 → 版本策略」选择「仅破解/无码」或「仅 AI 破解」。前者包含 AI 破解和标注为无码或流出的版本。未找到符合条件的版本时，订阅会继续检查。选择「破解/无码优先」仍允许普通版下载。默认规则用于新订阅，已有订阅请在「订阅」中单独修改。
- **核对下载和入库**　在「任务」处理待确认的候选，在「下载」查看进度和历史。「已入库的番号」显示媒体库中的影片，「下载历史 → 全部记忆足迹」保留看过、曾入库和不收藏的记录。
- **下载标签**　在「设置 → 下载规则 → 下载投递」的「下载标签」填写（与下载分类相邻）。默认 `AV`，支持英文或中文逗号分隔多个标签（自动去空白、去重）。投递到 qBittorrent 下载器时会作为任务 tags 写入（通过 MoviePilot 下载链的 `label` 参数）；Transmission、rTorrent 等其他下载器不支持该标签语义，会忽略此字段并在界面提示。清空输入框则不设置自定义标签（qBittorrent 沿用 MoviePilot 内置种子标签）。

### 字幕搜索

在「字幕搜索」输入番号或关键词，也可以从影片详情进入。结果按影片和来源分组，选择所需语言即可下载。

在「设置 → 字幕」选择偏好语言和字幕站点。默认启用 SubtitleCat。MoviePilot 中具备字幕搜索能力或可通过通用 PT 字幕页搜索的站点可直接选择，沿用 MoviePilot 中的站点配置。

「已入库」可按字幕状态筛选。每个版本单独显示内封、外挂或中字标签。馒头字幕区的提示不会单独计为影片自带字幕。显示「未发现字幕」或仅有「中字标签」时，可点「补字幕」，插件会按偏好语言查找一份字幕，保存到视频旁边，再通知媒体库刷新。

**批量补字幕**　选择「未发现字幕」，可用番号、片名或演员缩小范围。点击「批量补字幕」，核对版本数后选择「开始补字幕」。任务会逐个处理当前筛选下的所有可补版本，包括尚未滚动显示的影片。切换页面后任务继续，回到「已入库」可查看进度或停止。停止或重载插件不会撤销已保存的字幕。再次运行会跳过已补齐的版本。

「设置 → 字幕 → 新片下载完成后自动补字幕」默认开启。仅处理插件新完成的下载，等媒体库收录后再检查。任意语言的字幕轨、同名外挂或中字标签都会阻止重复下载。支持 SRT、ASS、SSA、VTT 和能唯一匹配文本字幕的 ZIP，已有字幕不会被覆盖。

**下载与媒体库分开存放时**，进入「设置 → 媒体库 → 补字幕允许目录」，读取媒体库目录并勾选整理后的路径，也可逐个添加 MoviePilot 容器内的绝对路径。保存后点击「检查已保存目录」，再刷新「已入库」。例如下载到 `/data/downloads/av`，硬链接到 `/data/media/av`，只需授权后者。两端应挂载相同路径，插件也兼容媒体服务器的 `/Media/` 对应容器的 `/media/`。勾选后仅允许选中的目录，全部清空后恢复默认媒体目录和下载保存目录。单片、批量、自动补字幕共用这项设置。

SubtitleCat 每批检查 8 条来源。没有找到符合偏好语言的可下载字幕时，会自动检查下一批，单次搜索最多自动检查 24 条。列表还有未检查的来源时，可以点「继续检查」，每次接着查 8 条。

自定义源需提供公网 HTTPS JSON 接口，搜索地址使用 `{number}` 传入番号或关键词。默认读取顶层数组和每项的 `title`、`language`、`downloadUrl`。接口结构有差异时，可在添加源时设置字段路径，例如 `data.items`。下载地址须与搜索接口同域，可填写相对地址。

## 刮削整理核心（v1.3，后端阶段）

v1.3 起在 `scraper/` 子包内干净室实现刮削整理核心；阶段 1 已交付多源元数据聚合、缓存、源健康统计与配置/状态 API；阶段 2 交付 Emby/Jellyfin 兼容 NFO、2:3 封面裁切、中文角标与 extrafanart 剧照落盘；阶段 3 交付本地整理队列、完成判定、命名模板/分流、硬链接/复制/移动、失败恢复及与洗版/字幕的边界。v1.5.0 已在设置台接入「存储与目录」栏（选择 MP 目录、AV 子目录、整理开关与媒体源说明），并重建 `frontend/dist`。

**刮削来源**：按 `javdb → r18 → javbus → dmm` 默认优先级，可在设置中调整顺序与启停。JavDB 完全复用插件现有详情链路（登录态、代理、冷却不变）；R18.dev 使用公开 JSON 接口；JavBus 与 DMM/FANZA 解析公开页面。新增来源不发送 Cookie、不接收 API Key，DMM 年龄确认页按 `blocked` 降级。每个来源的请求都经过插件代理与现有登录限流器，被拦/限流后进入冷却；单个来源失败只降级，不污染缓存；全部来源失败时回退上次成功缓存（标记 `stale`）。

**设置与状态 API**（均需插件 Bear 鉴权，设置保存在插件数据库，不接收代理或密钥）：

| API | 说明 |
| --- | --- |
| `GET/POST /scrape/settings` | 读取或合并保存设置：`enabled`、`sources`、`cache_ttl_hours`、`source_cache_ttl_days`、`request_timeout_seconds`、`min_interval_seconds`、`block_cooldown_hours`、`max_stills`、`output_dir`（手动落盘允许目录）、`poster_anchor`（`smart/center/right/left`，默认 `smart`）、`badge_enabled`。 |
| `GET ?number=&fresh=1` / `POST /scrape/meta` | 按番号聚合元数据，返回 `meta`、`field_sources`、逐源 `sources` 状态、`partial`/`cached`/`stale` 标记。 |
| `GET /scrape/status` | 不发起网络请求，返回设置、各源健康统计（成功/无结果/失败/被拦计数、冷却）、缓存条数与落盘能力（字体/Pillow 状态）。 |
| `POST /scrape/source/test` | `{source, number?}` 单源低频探测，受冷却与限流约束。 |
| `POST /scrape/write` | `{number, fresh?, options?}`：聚合后写到 `output_dir/<番号>/`；`options` 支持 `write_nfo`、`write_poster`、`write_extrafanart`、`badge_enabled`、`poster_anchor`、`max_stills`、`conflict_policy`。 |
| `GET/POST /organize/settings` | 读取/合并保存整理设置：`enabled`、`auto_from_downloads`（默认关）、`incoming_dirs`、`incomplete_dirs`、`library_dir`、`folder_template`、`file_template`、`mode`（默认 `hardlink`）、`move_enabled`（默认关）、`cross_device_policy`、`conflict_policy`、`settle_seconds`、`grace_seconds`、`routing_rules`、`write_nfo`、`write_poster`、`write_extrafanart`、`max_attempts`、`scan_interval_minutes`。 |
| `GET /organize/status` | 返回设置、队列计数、最近 50 条任务、台账条数与完成判定观察数，不触发文件操作。 |
| `POST /organize/scan` | `{enqueue?}`：扫描收件目录，跳过未完成目录/临时文件/旁车，按两次稳定性观察筛选；稳定候选可选入队（默认是）。 |
| `POST /organize/enqueue` | `{path, number?}`：path 必须是已配置 `incoming_dirs` 内的绝对路径且不在 `incomplete_dirs` 中。 |
| `POST /organize/run` | `{limit?}`：立即处理到期队列（与定时 worker 互斥）。 |
| `POST /organize/cancel` / `POST /organize/retry` | `{id}`：取消任务 / 重试失败、跳过或已取消任务。 |

**落盘规则**：输出 `<番号>.nfo`（Emby/Jellyfin 通用 movie NFO：标题/原名/简介/演员/片商/厂牌/系列/导演/日期/时长/标签/封面与剧照引用）、`poster.jpg` 与 `<番号>-poster.jpg`（严格 2:3；默认 `smart` 锚点会把 DMM 宽幅包装图裁到右侧正面，其余居中）、`extrafanart/fanartN.jpg`。中文字幕标记命中时在封面左上角绘制「中字」角标；字体使用随插件分发的 **Fusion Pixel Font 12px 简体（SIL OFL 1.1，来源与许可见 `resources/fonts/readme.md`）**，字体缺失/不可用时仍输出封面但跳过文字角标并标记 `badge_skipped`。落盘采用原子写，只覆盖本插件登记在目标目录 `.avhelper-writer.json` 中的文件，未知同名文件默认跳过（`conflict_policy=fail` 可预检拒绝且不写任何文件）；失败/警告通过返回体 `errors/warnings/conflicts/partial` 透出。

**本地整理规则**：

- **默认安全**：`mode=hardlink`（保做种）、`move_enabled=false`、`cross_device_policy=fail`、`conflict_policy=skip`、`auto_from_downloads=false`；`mode=move` 或 `cross_device_policy=move` 必须同时显式开启 `move_enabled`。跨盘硬链接失败不会静默转移动；只有显式设置 `copy`/`move` 才按策略执行。
- **完成判定**：不只看 mtime；必须位于 `incoming_dirs`、不在 `incomplete_dirs`、非临时后缀/符号链接、可读且非空，并且文件身份（dev/ino/大小/mtime/ctime）连续两次观察保持不变超过 `settle_seconds`。带下载完成信号的自动入队还会等待 `grace_seconds` 宽限期；等待/隔离期间不发起刮削请求、不消耗重试次数。
- **模板与分流**：目录/文件模板必须包含 `{number}`（渲染后再次校验）；支持 `{title}`、`{year}`、`{date}`、`{studio}`、`{series}`、`{actors}`、`{tags}`、`{version}`。`routing_rules` 按顺序匹配 `zhsub`、`uncensored`、`resolution`、`tags_any`、`size_min_mb`、`size_max_mb`，把影片放入相对子目录。
- **队列与恢复**：任务与文件归属台账持久化在插件 SQLite；租约过期自动恢复；执行前核对入队时的源文件身份，排队期间被替换则停止任务（人工重试按当前文件刷新身份）；硬链接/复制/移动先记录意图并记录视频身份，移动中断后按台账续作，不重复搬运；删源前重读当前移动授权/任务状态/占用并二次核对源与目标身份（同盘移动要求 `samefile`），任一不符即中止并保留源文件；放置前若出现活动下载/洗版占用或占用状态不可读则等待，不执行放置；目标同名未知文件绝不覆盖，冲突停在 `failed/skipped` 等人处理；失败按退避重试至 `max_attempts`，可手动重试/取消。元数据归属清单按内容哈希预登记，写盘中断后重跑仍识别本插件生成的文件；被用户改写过的文件不再视为本插件拥有，不会覆盖；原先不存在的目标用排他创建，已归属目标替换前复核内容哈希。
- **自动整理归属**：`auto_from_downloads` 默认关闭；开启后仅处理条目自带明确文件路径，或 `savePath` 为目录时由插件按种子 hash 向下载器解析出所属文件路径（超时/无法确定时安全跳过）。扫描与手工入队会排除现有下载队列中的活动下载与洗版占用番号/旧文件路径。
- **与洗版/字幕边界**：下载完成钩子排在现有洗版收尾之后、字幕补全之前；带 `wash_mode` 的洗版条目在自动整理侧直接跳过；整理器不搜索、不写、不删、不覆盖任何字幕文件，已有字幕旁车留在源目录，由现有字幕补全按入库后的目标文件处理；整理完成后仅尽力调用现有 Emby 刷新入口，不直接改媒体库数据库。

完整设计见[刮削整理核心设计方案](../../docs/AVHelper-刮削整理核心设计方案.md)，MoviePilot 目录绑定与媒体源集成的官方依据和限制见同文档第 8 节。

## 存储与目录（v1.5）

设置台新增「存储与目录」栏：选择 MoviePilot「设置 → 存储与目录」里的本地目录后，自动推导两个路径，无需再手填完整路径：

- **下载保存**：`<所选目录 download_path>/<AV 下载子目录>`，默认子目录 `成人`；
- **硬链接整理**：`<所选目录 library_path>/<AV 整理子目录>`，默认子目录 `AV`。

例如选择「目录2」（`/vol4/1000/qb下载2/download/` → `/vol4/1000/qb下载2/link/`），推导结果为下载 `/vol4/1000/qb下载2/download/成人`、整理 `/vol4/1000/qb下载2/link/AV`。

- **兼容旧配置**：旧 `savePath`、整理库/收件目录原样保留在插件里，不会被推导值覆盖写回。绑定模式为「自动匹配」时只按旧路径推荐目录，不切换现有路径；旧路径为空的新装环境才使用推导值。
- **高级覆盖**：开启后旧手填路径重新优先；显式选择的 MP 目录失效（被删除、路径被修改、改为远程存储或推导目录重叠）时会明确报错并阻止投递/整理，不静默回退旧路径。绑定标识基于目录路径，单纯修改目录显示名称不会导致绑定失效。
- **安全默认不变**：硬链接优先、移动关闭、跨盘失败不静默降级；不会因 MoviePilot 目录的整理方式（复制/移动）自动开启移动。
- **只读宿主配置**：只读取 MoviePilot 目录配置，不修改 MoviePilot 的任何设置。宿主目录读取失败时，自动匹配与关闭模式沿用已有手填路径；显式绑定无法解析时，下载与整理明确报错，只有开启高级覆盖且相应旧路径可用时才继续。

**JavDB 媒体源**：插件向 MoviePilot 注册 `javdb` 媒体源（电影），并提供 `recognize_media` / `search_medias` / `metadata_nfo` / `metadata_img` 同步与异步钩子。钩子只在请求来源为 `javdb` 或宿主来源配置包含 `javdb` 时生效，其他来源返回空值，不劫持 TMDB 等内置来源。NFO 使用 `<uniqueid type="javdb" default="true">`，图片映射 `poster.jpg` / `fanart.jpg` 并走插件 `/img` 代理。

**与「优先使用插件识别」的关系**：MoviePilot 的通用自动识别默认主源仍是 TheMovieDb；「优先使用插件识别」只控制插件辅助识别与内置识别的先后，不会把主识别源切换成 JavDB。要在通用识别中命中 JavDB，需在请求中显式指定 `javdb`，或宿主来源配置包含 `javdb`。插件内手动刮削、整理与下载不依赖该开关。

相关 API：`GET/POST /storage`（读取 MP 目录清单、当前绑定推导、推荐目录、整理开关与媒体源配置；保存目录选择、AV 子目录、高级覆盖与整理开关）。

## 反馈与许可

- 上游项目：[ssmengyan/MoviePilot-Plugins-AV](https://github.com/ssmengyan/MoviePilot-Plugins-AV)（[提交问题](https://github.com/ssmengyan/MoviePilot-Plugins-AV/issues) · [Telegram 讨论组](https://t.me/+viOEqkMVc4w3Yjg1)）
- 自用版仓库：[laoying6663/MoviePilot-Plugins](https://github.com/laoying6663/MoviePilot-Plugins)

反馈时请附上 MoviePilot 和插件版本、复现步骤。分享截图或日志前，请遮盖账号、密钥、站点地址和个人记录。

本插件仅面向成年人，不提供或托管影音内容。请遵守当地法律法规和所用站点的服务条款。

项目采用 [GPL-3.0](./license) 许可，保留原作者 ssmengyan 署名。感谢 [MoviePilot](https://github.com/jxxghp/MoviePilot) 和 [javdb-cli](https://github.com/FlanChanXwO/javdb-cli)。演员映射数据来自 [amane](https://github.com/sqzw-x/amane)，详见[第三方数据声明](resources/notice.md)。
