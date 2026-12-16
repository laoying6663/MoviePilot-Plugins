<script setup>
import { reactive, watch } from 'vue'

const props = defineProps({
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
  hostSdk: { type: Object, default: null },
})

const emit = defineEmits(['save', 'close'])

const MODULE_OPTIONS = [
  { key: 'tencentvideo_enabled', label: '腾讯视频', desc: '腾讯视频探索源' },
  { key: 'bilibili_enabled', label: '哔哩哔哩', desc: 'B站探索源' },
  { key: 'cctv_enabled', label: 'CCTV', desc: '央视探索源' },
  { key: 'mangguo_enabled', label: '芒果TV', desc: '芒果TV探索源' },
  { key: 'bangumidaily_enabled', label: 'Bangumi每日放送', desc: 'Bangumi 每日放送探索源' },
  { key: 'migu_enabled', label: '咪咕视频', desc: '咪咕视频探索源' },
  { key: 'iqiyi_enabled', label: '爱奇艺', desc: '爱奇艺探索源' },
]

function defaultConfig() {
  return {
    tencentvideo_enabled: false,
    bilibili_enabled: false,
    cctv_enabled: false,
    mangguo_enabled: false,
    bangumidaily_enabled: false,
    migu_enabled: false,
    iqiyi_enabled: false,
    iqiyi_cookie: '',
    iqiyi_refresh_cron: '',
  }
}

const form = reactive({ ...defaultConfig(), ...(props.initialConfig || {}) })

watch(
  () => props.initialConfig,
  value => {
    if (value && typeof value === 'object') {
      Object.assign(form, defaultConfig(), value)
    }
  },
  { deep: true },
)

function save() {
  emit('save', { ...form })
}

function cancel() {
  emit('close')
}
</script>

<template>
  <div class="es-config">
    <div class="es-config-head">
      <h2>探索服务聚合（自用版）</h2>
      <p>开启需要的探索源；联合搜索入口会自动出现在侧栏“发现”分组。</p>
    </div>

    <section class="es-config-section">
      <h3>探索源开关</h3>
      <div class="es-switch-grid">
        <label v-for="item in MODULE_OPTIONS" :key="item.key" class="es-switch-item" :class="{ checked: form[item.key] }">
          <input v-model="form[item.key]" type="checkbox" />
          <span class="es-switch-box" aria-hidden="true"></span>
          <span class="es-switch-text">
            <strong>{{ item.label }}</strong>
            <em>{{ item.desc }}</em>
          </span>
        </label>
      </div>
    </section>

    <section class="es-config-section">
      <h3>爱奇艺 Cookie</h3>
      <a
        class="es-doc-link"
        href="https://github.com/laoying6663/MoviePilot-Plugins/blob/main/plugins.v3/exploreservicesselfuse/README.md"
        target="_blank"
        rel="noopener noreferrer"
      >
        📖 查看爱奇艺 Cookie 获取教程
      </a>
      <label class="es-field">
        <span>Cookie</span>
        <textarea
          v-model="form.iqiyi_cookie"
          rows="3"
          placeholder="从爱奇艺浏览器复制 Cookie（含 __dfp），留空自动获取"
        ></textarea>
        <small>用于绕过爱奇艺风控，支持标准字符串、浏览器表格与 JSON 格式；也可以只粘贴 __dfp 的值，插件会自动补全为 __dfp=值</small>
      </label>
      <label class="es-field">
        <span>定时刷新周期（cron）</span>
        <input
          v-model="form.iqiyi_refresh_cron"
          type="text"
          placeholder="例如 0 */2 * * *，留空则不启用定时刷新"
        />
        <small>爱奇艺 Cookie 有效期较短，建议每 2 小时刷新一次，可在后台提前预热</small>
      </label>
    </section>

    <div class="es-config-actions">
      <button type="button" class="es-btn es-btn-secondary" @click="cancel">取消</button>
      <button type="button" class="es-btn es-btn-primary" @click="save">保存</button>
    </div>
  </div>
</template>

<style scoped>
.es-config {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 20px 22px 22px;
  color: rgb(var(--v-theme-on-surface, 255, 255, 255));
  max-height: 80vh;
  overflow-y: auto;
}

.es-config-head h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.es-config-head p {
  margin: 6px 0 0;
  font-size: 13px;
  opacity: 0.68;
}

.es-config-section {
  padding: 14px 16px;
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.045);
  border: 1px solid rgba(255, 255, 255, 0.09);
}

.es-config-section h3 {
  margin: 0 0 12px;
  font-size: 15px;
  font-weight: 650;
}

.es-switch-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 10px;
}

.es-switch-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.03);
  cursor: pointer;
  transition: border-color 0.2s, background 0.2s;
}

.es-switch-item.checked {
  border-color: rgba(22, 177, 255, 0.65);
  background: rgba(22, 177, 255, 0.12);
}

.es-switch-item input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}

.es-switch-box {
  flex: 0 0 auto;
  position: relative;
  width: 34px;
  height: 20px;
  border-radius: 999px;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.18);
  transition: background 0.2s;
}

.es-switch-box::after {
  content: "";
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  transition: transform 0.2s;
}

.es-switch-item.checked .es-switch-box {
  background: #16b1ff;
}

.es-switch-item.checked .es-switch-box::after {
  transform: translateX(14px);
}

.es-switch-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.es-switch-text strong {
  font-size: 13.5px;
  font-weight: 600;
}

.es-switch-text em {
  font-style: normal;
  font-size: 11.5px;
  opacity: 0.58;
}

.es-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 12px;
  font-size: 13px;
}

.es-doc-link {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  margin: 0 0 10px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid rgba(22, 177, 255, 0.5);
  background: rgba(22, 177, 255, 0.12);
  color: #4fc3f7;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  transition: background 0.2s, border-color 0.2s;
}

.es-doc-link:hover {
  background: rgba(22, 177, 255, 0.22);
  border-color: rgba(22, 177, 255, 0.8);
}

.es-field:first-of-type {
  margin-top: 0;
}

.es-field > span {
  font-weight: 600;
  opacity: 0.86;
}

.es-field input,
.es-field textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.16);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.05);
  color: inherit;
  font-size: 13px;
  font-family: inherit;
  outline: none;
  resize: vertical;
}

.es-field input:focus,
.es-field textarea:focus {
  border-color: rgba(22, 177, 255, 0.8);
}

.es-field small {
  font-size: 11.5px;
  opacity: 0.58;
  line-height: 1.5;
}

.es-config-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.es-btn {
  padding: 9px 22px;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  border: 1px solid transparent;
}

.es-btn-secondary {
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.08);
  border-color: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.16);
  color: inherit;
}

.es-btn-primary {
  background: linear-gradient(135deg, #16b1ff, #6c7bff);
  color: #fff;
}
</style>
