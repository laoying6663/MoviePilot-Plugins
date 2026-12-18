<script setup>
import { computed, getCurrentInstance, inject, onBeforeUnmount, onMounted, ref } from 'vue'
import { createApi } from './api.js'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: 'MihomoPanelSelfUse' },
  initialConfig: { type: Object, default: () => ({}) },
  showSave: { type: Boolean, default: true },
})

const emit = defineEmits(['save', 'close', 'switch'])
const toast = inject('moviepilot:toast', null)
const instance = getCurrentInstance()
const api = createApi(props)

const DEFAULTS = {
  enabled: true,
  api_url: '',
  secret: '',
  timeout: 8,
  proxy_url: '',
  delay_test_url: 'https://www.gstatic.com/generate_204',
  delay_test_timeout: 5000,
  auto_refresh: 10,
  max_delay_concurrency: 8,
  show_dashboard: true,
  dashboard_url: '',
  log_level: 'info',
  netcheck_mode: 'kernel',
  netcheck_interval: 30,
  netcheck_timeout: 6,
  netcheck_sites: [
    { name: '百度搜索', url: 'https://www.baidu.com/', via: 'direct' },
    { name: '网易云音乐', url: 'https://music.163.com/', via: 'direct' },
    { name: 'GitHub', url: 'https://github.com/', via: 'proxy' },
    { name: 'YouTube', url: 'https://www.youtube.com/', via: 'proxy' },
  ],
  allow_commands: true,
}

const DEFAULT_SITES_TEXT =
  '百度搜索|https://www.baidu.com/|direct\n' +
  '网易云音乐|https://music.163.com/|direct\n' +
  'GitHub|https://github.com/|proxy\n' +
  'YouTube|https://www.youtube.com/|proxy'

const cfg = ref({ ...DEFAULTS, ...(props.initialConfig || {}) })
const sitesText = ref(DEFAULT_SITES_TEXT)
const saving = ref(false)
const loading = ref(true)

const mobilePortraitQuery = typeof window !== 'undefined'
  ? window.matchMedia('(max-width: 760px) and (orientation: portrait)')
  : null
const isMobilePortrait = ref(Boolean(mobilePortraitQuery?.matches))
const fieldDensity = computed(() => (isMobilePortrait.value ? 'compact' : 'comfortable'))

function onMobilePortraitChange(event) {
  isMobilePortrait.value = event.matches
}

function sitesToText(sites) {
  if (!Array.isArray(sites) || !sites.length) return DEFAULT_SITES_TEXT
  return sites
    .map((site) => `${site.name || ''}|${site.url || ''}|${site.via === 'proxy' ? 'proxy' : 'direct'}`)
    .join('\n')
}

function textToSites(text) {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'))
    .map((line) => {
      const parts = line.split('|').map((part) => part.trim())
      if (parts.length < 2) return null
      let url = parts[1]
      if (!/^https?:\/\//i.test(url)) url = `https://${url}`
      const via = (parts[2] || 'direct').toLowerCase() === 'proxy' ? 'proxy' : 'direct'
      return { name: parts[0], url, via }
    })
    .filter(Boolean)
}

function toastMsg(kind, message) {
  if (toast && typeof toast[kind] === 'function') toast[kind](message)
}

onMounted(async () => {
  instance?.emit('layout', { maxWidth: '68rem' })
  mobilePortraitQuery?.addEventListener?.('change', onMobilePortraitChange)
  try {
    const cur = await api.get('/config')
    cfg.value = { ...DEFAULTS, ...(props.initialConfig || {}), ...(cur || {}) }
    sitesText.value = sitesToText(cfg.value.netcheck_sites)
  } catch (e) {
    toastMsg('error', '加载配置失败：' + e.message)
  } finally {
    loading.value = false
  }
})

// 保存契约：把配置作为事件参数交给宿主（MP 3.2.1 的配置弹窗会把该参数 PUT 到 /plugin/{id}），
// 不要再自己 POST，否则宿主收到 undefined 会报“参数不正确”。
function save() {
  saving.value = true
  try {
    emit('save', { ...cfg.value, netcheck_sites: textToSites(sitesText.value) })
  } finally {
    saving.value = false
  }
}

onBeforeUnmount(() => {
  mobilePortraitQuery?.removeEventListener?.('change', onMobilePortraitChange)
})

defineExpose({ save })
</script>

<template>
  <v-card variant="tonal" class="pa-4 ocp-config">
    <v-skeleton-loader v-if="loading" type="list-item@6" />
    <template v-else>
      <v-alert type="info" variant="tonal" density="compact" class="mb-3">
        API 地址只填 <code>http://飞牛NAS的IP:9090</code>（mihomo external-controller 根地址，容器部署填映射出来的 9090 端口），不要带 <code>/ui/...</code>（误填会自动纠正）。推荐 mihomo <b>v1.19.12</b> 及以上，是否支持会在面板「总状态」显示。
      </v-alert>
      <v-row dense>
        <v-col cols="12">
          <div class="ocp-cfg-section">连接</div>
        </v-col>
        <v-col cols="12">
          <v-switch
            v-model="cfg.enabled"
            label="启用插件"
            hint="关闭后侧栏入口、日志/速率采集与接口都不再工作"
            persistent-hint
          />
        </v-col>
        <v-col cols="12" md="8">
          <v-text-field
            v-model="cfg.api_url"
            label="Mihomo API 地址（external-controller）"
            placeholder="http://192.168.1.100:9090"
            hint="填飞牛 NAS 局域网 IP + 映射的 external-controller 端口（默认 9090），不要填面板 /ui 地址"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model="cfg.secret"
            label="API 密钥（secret，可留空）"
            type="password"
            hint="config.yaml 中 secret 的值；未设置 secret 时留空"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.timeout"
            label="请求超时（秒）"
            type="number"
            min="2"
            hint="默认 8 秒"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12">
          <div class="ocp-cfg-section">刷新与日志</div>
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.auto_refresh"
            label="自动刷新间隔（秒）"
            type="number"
            min="0"
            hint="0 表示关闭自动刷新，默认 10 秒"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-select
            v-model="cfg.log_level"
            :items="['debug', 'info', 'warning', 'error']"
            label="日志采集级别"
            hint="mihomo /logs 的 level 参数"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12">
          <div class="ocp-cfg-section">访问检查</div>
        </v-col>
        <v-col cols="12" md="4">
          <v-select
            v-model="cfg.netcheck_mode"
            :items="[{ title: '内核（mihomo 内核测速）', value: 'kernel' }, { title: 'MP 网络', value: 'mp' }, { title: 'Mihomo 代理', value: 'clash' }]"
            label="访问检查视角"
            hint="内核：由 mihomo 内核直接测速；MP 网络：由 MoviePilot 容器测速；Mihomo 代理：经 mihomo 代理端口测速"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.netcheck_interval"
            label="访问检查间隔（秒）"
            type="number"
            min="0"
            hint="默认 30，0 表示只手动检查"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.netcheck_timeout"
            label="访问检查超时（秒）"
            type="number"
            min="2"
            hint="默认 6"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="6">
          <v-text-field
            v-model="cfg.proxy_url"
            label="Mihomo 代理地址（可选）"
            placeholder="http://192.168.1.100:7892"
            hint="“Mihomo 代理”视角测速用的代理地址；留空自动用 API 主机 + mixed-port/port 拼接。容器端口映射与容器内端口不一致时填写"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="6">
          <v-textarea
            v-model="sitesText"
            label="访问检查站点"
            rows="4"
            auto-grow
            hint="每行一个：名称|URL|direct/proxy；direct=直连，proxy=国外站点走所选通道"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12">
          <div class="ocp-cfg-section">命令</div>
        </v-col>
        <v-col cols="12">
          <v-switch
            v-model="cfg.allow_commands"
            label="允许远程操作命令"
            hint="关闭后 /mh_node、/mh_mode、/mh_refresh 只返回提示；查询命令不受影响"
            persistent-hint
          />
        </v-col>
        <v-col cols="12">
          <div class="ocp-cfg-section">测速与完整面板</div>
        </v-col>
        <v-col cols="12" md="8">
          <v-text-field
            v-model="cfg.delay_test_url"
            label="测速地址"
            hint="默认 https://www.gstatic.com/generate_204"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.delay_test_timeout"
            label="测速超时（毫秒）"
            type="number"
            min="1000"
            hint="默认 5000"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4">
          <v-text-field
            v-model.number="cfg.max_delay_concurrency"
            label="测速并发数"
            type="number"
            min="1"
            max="32"
            hint="默认 8"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="8">
          <v-text-field
            v-model="cfg.dashboard_url"
            label="完整面板地址（metacubexd 等）"
            placeholder="http://192.168.1.100:18091"
            hint="“完整面板”按钮打开的地址：论坛 compose 的 metacubexd 填 http://NAS_IP:18091；内核自带 UI 填 http://NAS_IP:9090/ui/"
            persistent-hint
            :density="fieldDensity"
          />
        </v-col>
        <v-col cols="12" md="4" class="d-flex align-center">
          <v-switch
            v-model="cfg.show_dashboard"
            label="显示完整面板按钮"
            hint="在新窗口打开完整面板"
            persistent-hint
          />
        </v-col>
      </v-row>

      <v-row v-if="props.showSave" class="justify-end mt-2" no-gutters>
        <v-btn color="primary" :loading="saving" @click="save">保存配置</v-btn>
      </v-row>
    </template>
  </v-card>
</template>

<style scoped>
.ocp-cfg-section {
  margin: 10px 0 2px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  opacity: 0.68;
}
.ocp-cfg-section:first-child {
  margin-top: 0;
}

@media (max-width: 760px) and (orientation: portrait) {
  .ocp-config {
    padding: 12px !important;
  }
  .ocp-config :deep([class~='v-field']) {
    min-height: 40px;
  }
  .ocp-config :deep([class~='v-messages']) {
    font-size: 11px;
    line-height: 1.3;
  }
  .ocp-config :deep([class~='v-input__details']) {
    padding-top: 1px;
  }
}
</style>
