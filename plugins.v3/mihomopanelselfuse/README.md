# Mihomo 控制面板（自用版）

当前版本：v1.1.0，插件 ID：`MihomoPanelSelfUse`。

在 MoviePilot 里直接查看和管理**容器部署的 mihomo**（如飞牛 fnOS Docker 里的 `metacubex/mihomo`）：状态总览、策略组与节点切换、延迟测速、访问检查、日志查看，以及重载配置、重启内核、清缓存、运行时快捷开关；支持 TG 按钮命令与仪表盘组件。

> 本插件基于 [LXT-A-X/MoviePilot-Plugins](https://github.com/LXT-A-X/MoviePilot-Plugins) 的「OpenClash 控制面板」v1.12.6 二次开发，去掉了 OpenWrt/LuCI 专属功能，改为适配容器部署 mihomo 的 external-controller 原生接口，并保留原仓库署名。

---

## 一、功能

- **总状态**：内核版本与版本兼容状态（全功能支持 / 部分功能受限 / 版本过旧，并列出缺失功能与推荐版本）、代理模式（rule/global/direct）、连接数、内存占用、实时上传/下载速率、累计流量、允许局域网、IPv6。
- **端口**：HTTP / SOCKS / REDIR / MIXED / TPROXY / TUN。
- **策略组**：
  - 按配置顺序展示全部策略组，支持节点切换、单项测速、整组测速（显示进度与成功/超时数量）。
  - `Selector` 组点击即切换；`URLTest` / `Fallback`（以及 OpenClash 的 `Smart`）自动策略组点击节点会锁定该节点，插件持续守护锁定，点「恢复自动」清除锁定回到自动选路。
  - `LoadBalance` / `Relay` 组只读展示，仅支持测速。
- **访问检查**：三种视角——`内核`（由 mihomo 内核直接测速）、`MP`（MoviePilot 容器网络）、`Mihomo`（经 mihomo 代理端口测速）；逐站加载、定时自动采集、支持立刻检查。
- **快捷操作**：关闭连接、重载配置、重启内核、清 DNS 缓存、清 Fake-IP 缓存。
- **快捷设置（运行时生效）**：允许局域网（allow-lan）、IPv6、域名嗅探（sniffing）。
- **订阅源**：列出 proxy-provider 及节点数、更新时间，支持手动刷新订阅。
- **日志**：插件日志 + mihomo 内核实时日志。
- **手机适配**：手机竖屏下拆分子页签、弹窗顶栏与页签吸顶，优化节点与按钮触控尺寸，设置页分区并吸底保存。
- **TG 命令**：`/mh_status`、`/mh_check`、`/mh_node`（分页按钮选择组和节点）、`/mh_mode`、`/mh_auto`、`/mh_refresh`、`/mh_help`；微信等渠道自动使用纯文本。
- **仪表盘**：全宽组件（状态、访问检查、策略组与节点）。

## 二、安装

1. 在 MoviePilot V3「插件市场」添加本仓库地址：
   ```
   https://github.com/laoying6663/MoviePilot-Plugins
   ```
2. 刷新市场，搜索「Mihomo 控制面板（自用版）」并安装。
3. 打开插件设置，填写：
   - **Mihomo API 地址**：`http://<飞牛NAS IP>:9090`（容器映射出来的 external-controller 根地址，不要带 `/ui/...`，误填会自动纠正）。
   - **API 密钥（secret）**：`config.yaml` 里的 `secret` 值；没有设置 secret 时留空即可。
   - **Mihomo 代理地址（可选）**：`Mihomo 代理` 视角测速用的代理地址，如 `http://<NAS IP>:7892`。留空会自动用 API 主机 + mihomo 的 `mixed-port` / `port` 拼接（容器端口一一映射时可直接用）。
   - **完整面板地址**：`http://<NAS IP>:18091`（metacubexd），或内核自带 UI 的 `http://<NAS IP>:9090/ui/`。
4. 保存后刷新插件页。

### 对应论坛的 mihomo 容器部署

参考飞牛社区帖 [《网络配置指南 (Mihomo/Clash Docker 容器化部署)》](https://club.ugnas.com/forum.php?mod=viewthread&tid=4533) 的 Compose：

```yaml
services:
  mihomo:
    image: metacubex/mihomo:latest
    container_name: mihomo
    restart: always
    network_mode: bridge
    ports:
      - "7890:7890"  # HTTP 代理端口
      - "7891:7891"  # SOCKS5 代理端口
      - "7892:7892"  # 混合代理端口
      - "9090:9090"  # 外部控制面板 API 端口
    volumes:
      - /volume1/docker/clash:/root/.config/mihomo
  metacubexd:
    image: ghcr.io/metacubex/metacubexd:latest
    container_name: metacubexd
    restart: always
    ports:
      - "18091:80"
```

插件配置对应关系：

| 插件设置 | 填写内容 | 说明 |
|---|---|---|
| Mihomo API 地址 | `http://<NAS IP>:9090` | 对应 `9090:9090` 映射；`config.yaml` 里需有 `external-controller: 0.0.0.0:9090`（或至少监听可被局域网访问的地址） |
| API 密钥（secret） | `config.yaml` 中的 `secret` | 未设置可留空 |
| Mihomo 代理地址 | 留空即可 | 默认用 API 主机 + `mixed-port`（论坛 compose 为 7892，端口一一映射）；映射不一致时手填 `http://<NAS IP>:<映射端口>` |
| 完整面板地址 | `http://<NAS IP>:18091` | 对应 metacubexd 的 `18091:80` 映射 |

> MoviePilot 容器需要能访问 NAS 局域网 IP 的 `9090` 端口（API）；使用「Mihomo 代理」视角测速时还需要能访问 `7892`（或你填写的代理端口）。

## 三、使用

### 面板

- 顶部方块区：总状态、快捷操作、快捷设置、代理模式/内核控制、订阅源、访问检查、端口。
- 策略组：点组名切换组，点节点切换/锁定；「测本组延迟」批量测速并显示进度。
- 访问检查：
  - **内核**：由 mihomo 内核直接测速（`/proxies/{name}/delay`、`/group/{name}/delay`）。
  - **MP**：由 MoviePilot 容器测速（国内直连、国外走 MP 配置的代理）。
  - **Mihomo**：经 mihomo 代理端口测速。
- 日志页：插件日志 / 内核日志切换。

### Telegram 命令

| 命令 | 说明 |
|---|---|
| `/mh_status` | 查看状态与全部策略组 |
| `/mh_check` | 访问检查（按设置里的视角） |
| `/mh_node` | 列出策略组；点按钮选择组→节点切换/锁定 |
| `/mh_mode` | 列出规则模式；按钮切换 |
| `/mh_auto 组名` | 恢复自动策略组（URLTest/Fallback/Smart）自动选路 |
| `/mh_refresh` | 刷新订阅节点 |
| `/mh_help` | 命令帮助 |

### 仪表盘

MoviePilot 首页 → 编辑仪表盘 → 添加组件 → 选择「Mihomo 状态」。

## 四、与原版「OpenClash 控制面板」的区别

- **移除 OpenWrt/LuCI 管理**：不再需要 OpenWrt 地址/用户名/密码，不再提供服务启停、运行模式（基础/TUN/MIX）、配置文件切换、区域绕过、DNS 代理、流媒体解锁、订阅流量/到期、CPU/负载等 OpenClash 专属功能。
- **改为 mihomo 原生接口**：
  - 重载配置：`PUT /configs?force=true {"path": ""}`（按容器内启动时的默认 `config.yaml` 热重载）。
  - 重启内核：`POST /restart`（mihomo 原地 re-exec；`metacubex/mihomo` 镜像 ENTRYPOINT 为 `/mihomo`，配合 `restart: always` 即使退出也会被 Docker 拉起）。
  - 清缓存：`POST /cache/dns/flush`、`POST /cache/fakeip/flush`。
  - 快捷设置：`PATCH /configs`（`allow-lan`、`ipv6`、`sniffing`）。
  - 实时速率/内存：后台流式读取 `/traffic` 与 `/memory`（HTTP JSON 行，不需要额外 websocket 依赖）。
- **secret 可选**：不再强制填写 Dashboard 密码。
- **自动组锁定**：从仅支持 Smart 扩展到 mihomo 的 `URLTest` / `Fallback`，恢复自动用 `DELETE /proxies/{name}` 清除 `fixed`。
- **命令与命名**：命令前缀改为 `/mh_*`，插件 ID 为 `MihomoPanelSelfUse`，与上游 OpenClashPanel 可共存。

## 五、注意事项

- **版本要求**：插件会在「总状态」显示当前内核版本和兼容状态。推荐 mihomo **v1.19.12 及以上**（论坛 Compose 的 `metacubex/mihomo:latest` 即可）；最低可用 v1.18.0（缺「清 DNS 缓存」与自动组锁定/恢复自动），v1.19.0+ 支持自动组锁定/恢复自动，v1.19.12+ 支持清 DNS 缓存。
- 重载配置、重启内核、切换运行模式都会让代理短暂中断，操作前请确认。
- 重启内核依赖容器 ENTRYPOINT 为 `/mihomo` 且建议 `restart: always`（论坛 compose 已设置）。
- secret 留空时请勿把 `9090` 暴露到公网；局域网使用也建议在 `config.yaml` 里设置一个 `secret`。
- 「重载配置」重载的是 mihomo 容器内启动时使用的默认配置文件（即挂载的 `/volume1/docker/clash/config.yaml`）；如果你在容器里用其他路径启动，请改用「重启内核」。
- 插件日志文件位于 MoviePilot 的 `config/logs/plugins/mihomopanelselfuse.log`。

## 六、依赖

- MoviePilot V3
- mihomo（`metacubex/mihomo`）并开启 `external-controller`
- `httpx`（MoviePilot 宿主已自带，本插件不新增 Python 依赖）
