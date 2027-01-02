# 🎬 MoviePilot-Plugins

![MoviePilot](https://img.shields.io/badge/MoviePilot-%3E%3D3.0.0-007ec6?logo=python&logoColor=white)
![Active Plugins](https://img.shields.io/badge/%E5%9C%A8%E7%BB%B4%E6%8A%A4%E6%8F%92%E4%BB%B6-5-2ea44f)
![Archived Plugins](https://img.shields.io/badge/%E5%B7%B2%E5%BA%9F%E5%BC%83%E5%BD%92%E6%A1%A3-1-9e9e9e)

MoviePilot 第三方个人维护插件库（自用版），主要维护个人自用与二次开发插件，覆盖企业微信可信 IP / Cookie 保活、M-Team 收藏卡管理、探索服务聚合与联合搜索增强、容器部署 mihomo 控制面板，以及 AV 资源助手（自用版）。部分代码来自开源社区项目，日常使用推荐优先选择 [MoviePilot 官方插件库](https://github.com/jxxghp/MoviePilot-Plugins)。

> [!IMPORTANT]
> **版本维护说明**：本仓库在维护的插件均已适配 **MoviePilot V3**；`plugins.v2/` 仅保留动态企微插件旧实现作为 V2 兼容存档，V2 版本及以前版本不再继续维护。
>
> **插件区分说明**：自用版插件名称带有「（自用版）」字样，用于和官方或上游插件区分；`探索服务聚合（自用版）` 与 `AV 资源助手（自用版）` 分别使用独立插件 ID `ExploreServicesSelfUse`、`AVHelperSelfUse`，下载量与评分从零开始单独统计，不再沿用原 `ExploreServices`、`AVHelper` 的统计。

## 📦 插件列表（V3 在维护 · 5）

| # | 插件名称 | 插件 ID | 最新版本 | 功能简介 | 标签 |
|:---:|---|---|:---:|---|---|
| 1 | <a href="./plugins.v3/dynamicwechatselfuse/README.md"><img src="./icons/Wecom_A.png" width="18" height="18" align="absmiddle" /> <b>动态企微可信IP（自用版）</b></a> | `DynamicWeChatSelfUse` | `v5.0.8` | 动态维护企业微信应用可信 IP 并保活 Cookie，支持 CookieCloud 与本地扫码登录，通知统一走 MoviePilot 内置微信渠道 | 消息通知 |
| 2 | <img src="./icons/MtCardManager.png" width="18" height="18" align="absmiddle" /> **MTeam卡片管家（自用版）** | `MtCardManager` | `v1.2.12` | 管理 M-Team 收藏卡，支持行情查看、重复卡挂单和交易记录 | 卡片,PT,魔力争霸 |
| 3 | <a href="./plugins.v3/exploreservicesselfuse/README.md"><img src="./icons/ExploreServices.png" width="18" height="18" align="absmiddle" /> <b>探索服务聚合（自用版）</b></a> | `ExploreServicesSelfUse` | `v3.4.7` | 统一管理和配置探索数据源，并提供多来源联合搜索、来源筛选、站点选择搜索与订阅增强 | 探索 |
| 4 | <a href="./plugins.v3/mihomopanelselfuse/README.md"><img src="./icons/MihomoPanel.png" width="18" height="18" align="absmiddle" /> <b>Mihomo 控制面板（自用版）</b></a> | `MihomoPanelSelfUse` | `v1.1.0` | 在 MoviePilot 中管理容器部署的 mihomo：状态总览、策略组切换与测速、访问检查、重载配置/重启内核/清缓存、日志与仪表盘 | 网络代理 |
| 5 | <a href="./plugins.v3/avhelperselfuse/README.md"><img src="./icons/AVHelper.png" width="18" height="18" align="absmiddle" /> <b>AV 资源助手（自用版）</b></a> | `AVHelperSelfUse` | `v1.6.0` | JAV 榜单/演员/详情浏览，番号与演员订阅，字幕搜索与补全，PT 选种下载与通知（Vue 联邦界面，需要 MoviePilot ≥ 3.1.0） | 发现 |

## 🧩 功能详情与更新日志

点击下方分类面板展开查看对应插件的功能特点与版本历史：

<details>
<summary><b>🔔 消息通知与网络</b>（共 2 个插件，点击展开详情与更新日志）</summary>

> <details>
> <summary><img src="./icons/Wecom_A.png" width="16" height="16" align="absmiddle" /> <b>动态企微可信IP（自用版）</b> <code>DynamicWeChatSelfUse</code> — <code>v5.0.8</code> · <i>动态维护企业微信应用可信 IP 并保活 Cookie</i></summary>
>
> - **核心特点**：🌐 定时检测公网 IP 并自动写回企微应用可信 IP 列表 · 🍪 Cookie 持久化与 CookieCloud / 本地扫码登录 · 🧭 支持多网络出口 `||wan` 语法与指定 URL 获取 IP · 📱 详情页按需弹出短信验证码输入框 · 🔔 通知统一交由 MoviePilot 内置微信渠道发送
> - **使用教程**：[📖 查看《动态企微可信IP（自用版）使用教程》](./plugins.v3/dynamicwechatselfuse/README.md)（也可从 MoviePilot 插件详情页的「使用文档」或详情页底部「查看使用教程」按钮进入）
> - **V3 更新记录**：
>   - v5.0.8: 插件作者署名改为自用版维护者在前、原作者在后。
>   - v5.0.7: 插件图标改用仓库完整地址，修复默认图标路径依赖宿主静态目录的问题。
>   - v5.0.6: 新增插件内使用教程与插件详情页教程入口，补充 plugin_readme 文档链接。
>   - v5.0.5: 通知和扫码二维码统一走 MoviePilot 内置微信渠道，沿用宿主接收人设置。移除插件内的渠道选择、接收人、第三方 Token 和依赖第三方渠道的延迟通知。插件卡片的作者链接指向自用版仓库。
>   - v5.0.4: 修复多应用部分失败被误判成功、多出口探测失败时仍使用旧 IP、扫码任务互相覆盖；减少重复探测和二维码下载。网页验证码改用 JSON 请求体提交。
>   - v5.0.3: 浏览器关闭加兜底，宿主关闭超时不再误报 ERROR；应用 ID 表单补充 `||wan` 多出口语法说明。
>   - v5.0.2: 修复通知渠道去重、异步文件锁释放、日志 IP 脱敏、指定接收人未参与发送等问题；二维码 base64 缓存减少重复编码；清理死代码。
>   - v5.0.1: 修复扫码后验证码输入框出现太慢、详情页轮询停表后再次扫码不弹卡片的问题；扫码等待循环改为零等待探测，详情页约 3 秒内弹出验证码卡片。
>   - v5.0.0: 精简为「只管可信 IP 与 Cookie 保活」，移除企业微信自建应用通知配置与回调能力，通知统一改用 MoviePilot 内置微信通知渠道；保留全部保活能力与 `/push_qr`、`/wxcode` 两条命令。
>   - v4.0.2: 验证码卡片改为按需自动弹出，新增只读状态接口 `GET /verify_state` 供详情页轮询。
>   - v4.0.1: 新增详情页短信验证码输入框与 `POST /verify_code` 提交端点，无需企微消息回调或 AI 全局助手。
>   - v4.0.0: 并入企业微信通知能力，同时保留动态可信 IP、CookieCloud 保活、扫码与验证码等旧功能。
>
>   <details>
>   <summary>查看更早的 V3 历史归档记录（8 条）</summary>
>
>   - v3.2.0: 插件 ID 改为 DynamicWeChatSelfUse，与官方同名插件共存；数据目录随之变更，旧 Cookie 与配置需重新扫码一次。
>   - v3.1.9: 插件更名「动态企微可信IP（自用版）」以区分官方同名插件；版本历史精简为一行。
>   - v3.1.8: 修复 Cookie 失效通知被一次性闩锁吞掉、永不重试的问题。
>   - v3.1.7: 修复配置反复保存/重载时通知渠道自我叠加。
>   - v3.1.6: 修复内建 CookieCloud 被误判为不可用（httpx 未跟随重定向）。
>   - v3.1.5: 修复企微通知静默失效（WeChat 与枚举名 Wechat 大小写不匹配）。
>   - v3.1.4: Cookie 保活周期改为可配置；重写 README。
>   - v3.1.3: 面板计时改为按时间戳实时计算，掉线时显示「已掉线」。
>
>   </details>
>
> - **更多说明**：开发者交接文档与使用细节见 [HANDOVER.md](HANDOVER.md)。
>
> </details>

> <details>
> <summary><img src="./icons/MihomoPanel.png" width="16" height="16" align="absmiddle" /> <b>Mihomo 控制面板（自用版）</b> <code>MihomoPanelSelfUse</code> — <code>v1.1.0</code> · <i>在 MoviePilot 中管理容器部署的 mihomo</i></summary>
>
> - **核心特点**：📊 状态总览与实时上下行速率/内存 · 🧭 策略组切换与整组测速（URLTest/Fallback 自动组锁定与恢复自动） · 🔍 访问检查三视角（内核/MP/Mihomo） · 🛠️ 重载配置、重启内核、清 DNS/Fake-IP 缓存与运行时快捷开关 · 🧩 版本兼容提示（内核版本 + 是否支持 + 缺失功能） · 📜 插件日志与内核日志 · 🤖 TG 命令 `/mh_*` 与仪表盘组件
> - **适配说明**：基于 LXT-A-X 的 OpenClash 控制面板 v1.12.6 二次开发，移除 OpenWrt/LuCI 依赖，改为 mihomo external-controller 原生接口，secret 可留空，适配飞牛 fnOS Docker 容器部署的 `metacubex/mihomo`（参考论坛 Compose 的 9090/7892/18091 端口映射）
> - **使用教程**：[📖 查看《Mihomo 控制面板（自用版）使用教程》](./plugins.v3/mihomopanelselfuse/README.md)
> - **V3 更新记录**：
>   - v1.1.0: 新增版本兼容性提示：面板总状态、顶栏和仪表盘显示 mihomo 内核版本与支持状态（全功能支持 / 部分功能受限 / 版本过旧），并列出当前版本缺少的功能与推荐升级版本（推荐 v1.19.12+）。
>   - v1.0.0: 基于 LXT-A-X 的 OpenClash 控制面板 v1.12.6 二次开发并适配容器部署的 mihomo：移除 OpenWrt/LuCI 管理，改用 mihomo 原生接口（PUT /configs 重载、POST /restart 重启内核、清 DNS/Fake-IP 缓存、PATCH /configs 快捷设置、/traffic 与 /memory 实时采集）；secret 改为可选；自动组锁定支持 URLTest/Fallback/Smart；命令前缀改为 /mh_*。
>
> </details>

</details>

<details>
<summary><b>🃏 收藏卡与 PT 工具</b>（共 1 个插件，点击展开详情与更新日志）</summary>

> <details>
> <summary><img src="./icons/MtCardManager.png" width="16" height="16" align="absmiddle" /> <b>MTeam卡片管家（自用版）</b> <code>MtCardManager</code> — <code>v1.2.12</code> · <i>管理 M-Team 收藏卡，支持行情查看、重复卡挂单和交易记录</i></summary>
>
> - **核心特点**：🃏 收藏卡总览与卡册统计 · 💹 行情查看与重复卡挂单 · 🛡️ 交易确认与接口限流保护 · 📜 交易记录与市场详情弹窗 · 🎨 适配 MoviePilot 玻璃拟态风格、明暗主题与手机端
> - **更新记录**：
>   - v1.2.12: 插件作者署名改为自用版维护者在前、原作者在后。
>   - v1.2.11: 修复挂单、买入和撤单参数传递。
>   - v1.2.10: 优化文字显示、缓存刷新和交易提示。
>   - v1.2.9: 优化市场详情弹窗，提高文字清晰度。
>   - v1.2.8: 界面统一为 MoviePilot 玻璃拟态风格，适配明暗主题与手机端。
>   - v1.2.7: 优化界面，支持查看撤单和市场详情。
>   - v1.2.6: 加快重复卡页面，行情按需查询；启用开关移至设置。
>   - v1.2.5: 设置页增加启用开关，默认关闭。
>   - v1.2.4: 补充版本历史，精简插件介绍。
>   - v1.2.3: 更换透明背景卡牌图标。
>   - v1.2.2: 优化接口限流、交易保护和价格建议。
>   - v1.2.1: 更新作者信息和仓库链接。
>   - v1.2.0: 导入 MTeam 卡片管家自用版。
>
> </details>

</details>

<details>
<summary><b>🧭 探索与联合搜索</b>（共 1 个插件，点击展开详情与更新日志）</summary>

> <details>
> <summary><img src="./icons/ExploreServices.png" width="16" height="16" align="absmiddle" /> <b>探索服务聚合（自用版）</b> <code>ExploreServicesSelfUse</code> — <code>v3.4.7</code> · <i>统一管理和配置探索数据源，提供多来源联合搜索与订阅增强</i></summary>
>
> - **核心特点**：🎬 聚合腾讯视频、哔哩哔哩、CCTV、芒果TV、Bangumi每日放送、咪咕视频、爱奇艺等探索源 · 🔎 多来源联合搜索与同作品合并 · 🎛️ 来源单选、默认片单与各来源专属筛选 · 🖼️ 豆瓣封面走宿主图片代理 · 🧲 卡片悬停站点选择搜索与爱心订阅 · ⚡ 电影/音乐直接订阅并即时更新爱心状态
> - **使用教程**：[📖 查看《探索服务聚合（自用版）使用教程》](./plugins.v3/exploreservicesselfuse/README.md)（含爱奇艺 Cookie 自动获取、手动复制、定时刷新与排障说明）
> - **V3 更新记录**：
>   - v3.4.7: 修复爱奇艺 Cookie 只粘贴 __dfp 值无法生效的问题，自动补全为 __dfp=值并更新配置提示与教程。
>   - v3.4.6: 修复爱奇艺 Cookie 自动获取卡住：改用宿主浏览器调度和快速页面加载，校验 __dfp，失败时快速回退并补充日志。
>   - v3.4.5: 海报加载失败自动退避重试并重置失败状态，修复豆瓣等来源首次打开偶发不显示封面的问题。
>   - v3.4.4: 新增插件使用教程（含爱奇艺 Cookie 获取与定时刷新说明），配置页和联合搜索页增加教程入口。
>   - v3.4.3: 插件作者署名改为自用版维护者在前、原作者在后。
>   - v3.4.2: 跨源身份补全覆盖同一来源重复条目，提升中英文影片合并稳定性。
>   - v3.4.1: 联合搜索补全 IMDb/TVDB 等来源的 TMDB 跨源身份与标题别名，支持中英文标题的同一影片合并。
>   - v3.4.0: 插件 ID 改为 ExploreServicesSelfUse，下载量从零独立统计；联合搜索增强近似标题合并，兼容译名差异较大的同部影片。
>   - v3.3.4: 修复订阅状态竞态与单来源直达详情竞态，补充媒体身份校验，并在窗口重新聚焦时刷新站点缓存。
>   - v3.3.3: 联合搜索点击单来源影片时直接打开详情页，多来源仍弹出来源选择。
>   - v3.3.2: 优化爱心订阅：电影与音乐直接订阅并立即更新爱心状态，失败自动回滚；取消订阅直接确认处理。
>   - v3.3.1: 优化联合搜索：图标改为内联 SVG、分页去重、增量查询库状态、缓存站点列表并支持 Esc 关闭弹窗。
>   - v3.3.0: 联合搜索卡片搜索按钮改为先弹出站点选择框，可勾选站点后再搜索资源。
>   - v3.2.3: 豆瓣封面改走宿主图片代理，修复联合搜索中豆瓣卡片不显示封面。
>   - v3.2.2: 来源列表同步宿主探索页（移除 TVDB，补上 MusicBrainz 与已启用扩展来源），各来源默认加载专属片单与筛选。
>   - v3.2.1: 来源改为单选，各来源默认加载各自片单与专属筛选，“全部来源”移到 TheMovieDb 前。
>   - v3.2.0: 新增探索同款类型/排序/风格/语言/评分筛选，默认 TheMovieDb 来源，打开即加载热门影片并支持加载更多。
>   - v3.1.8: 联合搜索海报悬停显示资源搜索与订阅按钮。
>   - v3.1.4: 来源分类改为本地筛选，切换不再重新搜索。
>   - v3.1.3: 切换来源筛选后自动重新搜索。
>   - v3.1.2: 联合搜索接入腾讯视频、哔哩哔哩、芒果TV、咪咕视频、爱奇艺及 CCTV 关键词搜索。
>   - v3.1.1: 修复联合搜索前端组件资源路径错误导致的加载失败。
>   - v3.1.0: 新增侧栏发现分组下的联合搜索页，同一作品合并显示各来源徽标；配置页改用 Vue 联邦组件。
>   - v3.0.3: 更名为探索服务聚合（自用版），补充作者信息。
>   - v3.0.2: 修复爱奇艺 Cookie 刷新与筛选参数映射，增强 Bangumi 空值容错，年份筛选动态化，统一失败响应。
>   - v3.0.1: 来自 KoWming/MoviePilot-Plugins 的 V3 实现基线：补齐全部 7 个探索源接口的 response_model，统一构造 schemas.MediaInfo DTO 并规范化字段，同步爱奇艺单集过滤、Cookie 预热刷新，修复咪咕少儿筛选、B 站国创版权筛选与识别缓存污染。
>   - v3.0.0: 迁移至 V3：腾讯视频、哔哩哔哩、CCTV、芒果TV、Bangumi 每日放送与咪咕视频改用 DDSRem-Dev 的 plugins.v3 实现，并新增聚合 LLL001a 的爱奇艺探索。
>
> </details>

</details>

<details>
<summary><b>🎞️ AV 资源</b>（共 1 个插件，点击展开详情与更新日志）</summary>

> <details>
> <summary><img src="./icons/AVHelper.png" width="16" height="16" align="absmiddle" /> <b>AV 资源助手（自用版）</b> <code>AVHelperSelfUse</code> — <code>v1.6.0</code> · <i>JAV 榜单/演员/详情浏览，番号与演员订阅，字幕搜索与补全，PT 选种下载与通知</i></summary>
>
> - **核心特点**：📊 榜单与演员浏览 · 🎞️ 番号/演员订阅与 PT 选种下载 · 📝 字幕搜索、补全与已入库批量补字幕 · 📺 Emby/Jellyfin 入库核对 · 🔔 通知与缓存治理 · 🧭 主界面左侧导航栏入口 · 🖥️ Vue 联邦界面（需要 MoviePilot ≥ 3.1.0）
> - **来源与许可**：复制自 [ssmengyan/MoviePilot-Plugins-AV](https://github.com/ssmengyan/MoviePilot-Plugins-AV) 的 `plugins.v3/avhelper` v1.2.7，保留原作者 **ssmengyan** 署名与 [GPL-3.0](./plugins.v3/avhelperselfuse/license) 许可；自用版在原版基础上调整显示名与作者署名顺序，并继续在本仓库进行二次改进（v1.2.9 新增老师/PT时间站点适配器）。仅供学习研究使用，请遵守当地法律法规。
> - **使用教程**：[📖 查看《AV 资源助手（自用版）使用教程》](./plugins.v3/avhelperselfuse/README.md)
> - **更新记录**：
>   - v1.6.0: 下载规则新增「下载标签」（默认 `AV`，支持逗号分隔多标签）：投递到 qBittorrent 时写入任务 tags，其他下载器忽略并在界面说明；新增主界面左侧导航栏「发现」分组入口（官方 `get_sidebar_nav` + `./AppPage` 全页联邦组件），可直接打开插件页。
>   - v1.5.0: 复用 MoviePilot「存储与目录」：设置台新增「存储与目录」栏，选择 MP 目录后自动推导 AV 下载目录（download 侧 + 成人子目录）与硬链接整理目录（link 侧 + AV 子目录），旧手填路径保留为高级覆盖；JavDB 注册为 MP 媒体源并提供识别/搜索/NFO/图片钩子（仅在来源为 javdb 时生效）；插件包内目录与可改名文件统一小写（仅保留宿主硬编码的 README.md 与 remoteEntry.js 两个文件名），同步更新导入与文档引用，避免在线更新路径大小写问题。
>   - v1.4.0: 插件 ID 改为 `AVHelperSelfUse`，下载量与评分从零独立统计；首次启用会自动迁移旧 `AVHelper` 的配置与默认数据目录（旧插件请先停用或卸载）。
>   - v1.3.4: 修复插件市场在线更新失败：将字体许可目录 resources/fonts/LICENSES 改为小写 licenses，避免 MoviePilot 递归拉取目录时将路径转小写导致 GitHub API 404（插件源码目录不存在）；索引补充 v3: true 标记。
>   - v1.3.3: 阶段 3：新增本地整理队列与 /organize/* API——命名模板保留番号、按特征分流、默认硬链接（复制/移动显式开关）、未完成目录隔离与稳定性/宽限期完成判定、持久化队列与中断恢复、冲突不覆盖；自动整理默认关闭，洗版条目跳过，不写/不删字幕文件。
>   - v1.3.2: 阶段 2：新增 /scrape/write 落盘——Emby/Jellyfin 兼容 NFO、2:3 封面裁切、中文字幕角标（随附 SIL OFL 1.1 的 Fusion Pixel Font）与 extrafanart 剧照；图片下载复用代理/限流/域名白名单，原子写与归属清单防覆盖未知文件。
>   - v1.3.1: 阶段 1：新增干净室自研多源刮削核心后端（JavDB 复用现有链路 + R18.dev/JavBus/DMM 公开源适配），字段级合并、单源/聚合缓存、源健康统计、冷却与失败降级，提供 /scrape/settings、/scrape/meta、/scrape/status、/scrape/source/test API；前端页面待 Node 构建环境就绪后接入。
>   - v1.3.0: 阶段 0：完成干净室自研刮削整理核心设计方案（多源聚合、缓存与源健康、NFO/封面/角标/剧照落盘、本地整理队列与恢复、配置接口及洗版/字幕边界），代码将在后续阶段分步落地。
>   - v1.2.9: 新增老师（NicePT）与 PT时间（PTTime）专用站点适配器：番号搜索和 PT 广场可读取站点 9kg 资源，解析 NexusPHP 列表（标题、副标题、大小、做种/下载数、发布时间、促销系数、H&R 标记、详情与下载链接），沿用站点 Cookie、现有防频控与下载链路。
>   - v1.2.8: 导入 AV 资源助手（自用版）：复制自 ssmengyan/MoviePilot-Plugins-AV 的 plugins.v3/avhelper v1.2.7，保留原作者 ssmengyan 署名与 GPL-3.0 许可；显示名改为「AV 资源助手（自用版）」，作者署名自用版维护者在前、原作者在后，功能暂与上游一致。
>   - v1.2.7: 详情页新增分类标签，App 模式点击实时获取并校验预告片，官网模式展示分类与 JavDB 入口，支持强制刷新绕过旧缓存。
>   - v1.2.6: 修复馒头字幕区标记导致自动和批量补字幕被跳过的问题。仅有中字标签的影片也可手动补字幕。
>   - 更早的版本历史见 [package.v3.json](./package.v3.json) 与上游仓库。
>
> </details>

</details>

## 🗄️ 已废弃插件（不再维护 · 1）

| # | 插件名称 | 插件 ID | 归档版本 | 原功能简介 | 标签 |
|:---:|---|---|:---:|---|---|
| 4 | <img src="./icons/Parking_A.png" width="18" height="18" align="absmiddle" /> ~~不可躺自动抢车位~~ | ~~`ParkingBot`~~ | `v1.54.2` | 自动把车停到他人私家车位赚金币，停够时长后自动挪车结算，可选自动买车与以旧换新 | 游戏助手 |

<details>
<summary>📜 查看已废弃插件历史归档说明（共 1 个）</summary>

> <details>
> <summary><img src="./icons/Parking_A.png" width="16" height="16" align="absmiddle" /> <del>不可躺自动抢车位 (ParkingBot)</del> — <code>v1.54.2</code> · 已废弃 · <i>自动把车停到他人私家车位赚金币</i></summary>
>
> - **归档说明**：该插件已停止维护，并已从 `package.v3.json` 插件索引中移除，不再通过插件市场提供安装；源码目录与历史记录仅作归档保留。
> - **原功能**：复用「站点管理」中 `tangpt.top` 的登录态，自动停车、挪车结算，支持自动买车、以旧换新、数据统计、经验值面板与通知铃铛。
> - **最后更新记录**：
>   - v1.54.2: 修复皮皮秀购买后要再点一次才显示「使用中」并重复扣钱的问题。
>   - v1.54.1: 修复「我的车位」贴条失败后页面仍显示旧车辆状态的问题。
>   - v1.54.0: 新增「金币流水」，车市新增按分类锁定换新。
>   - v1.53.2: 界面规范化与对比度、负边距、状态文案优化。
>   - v1.53.1: 时间口径统一按北京时间。
>   - v1.53.0: 新增「个性化」场景与皮皮秀合并页。
>   - v1.52.2: 刷购车/以旧换新经验期间禁止自动买车与自动换新。
>   - v1.52.0: 新增自动刷购车/以旧换新经验开关，回收率改读真实配置。
>   - 更早的版本历史已随废弃归档保留在 Git 提交记录中。
>
> </details>

</details>

## 📖 使用与注意事项

- **安装与配置**：在 MoviePilot V3「插件市场」中添加本仓库地址后按需安装；具体配置请阅读各插件配置页内的说明。
  ```
  https://github.com/laoying6663/MoviePilot-Plugins
  ```
- **关于探索服务聚合的插件 ID**：`ExploreServicesSelfUse` 为独立的新插件 ID，下载量从 0 单独累计。此前安装过旧 ID `ExploreServices` 的用户需要重新安装并启用新插件，再重新勾选探索源和填写爱奇艺 Cookie；旧插件可停用或卸载，避免侧栏出现重复入口。
- **关于动态企微可信IP**：通知和扫码二维码均走 MoviePilot 内置微信通知渠道，插件配置页不再维护独立渠道配置；V2 旧实现仅在 `plugins.v2/` 中存档。
- **关于 Mihomo 控制面板（自用版）**：适配容器部署的 mihomo（不再需要 OpenWrt/LuCI）；插件设置填写 `http://<NAS IP>:9090` 与 `config.yaml` 的 `secret`（未设置可留空）即可，详见 [插件使用教程](./plugins.v3/mihomopanelselfuse/README.md)。
- **关于 AV 资源助手（自用版）**：复制自 [ssmengyan/MoviePilot-Plugins-AV](https://github.com/ssmengyan/MoviePilot-Plugins-AV) 的 `AVHelper` v1.2.7，遵循 GPL-3.0 许可并保留原作者 ssmengyan 署名。插件 ID 已改为 `AVHelperSelfUse`，下载量与评分从 0 单独累计；旧 ID `AVHelper` 用户需先停用或卸载旧插件，再安装并启用新插件，首次启动会自动迁移旧配置与默认数据目录，之后请在配置页核对设置，详见 [插件使用教程](./plugins.v3/avhelperselfuse/README.md)。
- **问题反馈**：本库插件均为个人维护，使用异常请先检查站点登录态 / Cookie / 网络连通性，并附上相关日志再反馈。
