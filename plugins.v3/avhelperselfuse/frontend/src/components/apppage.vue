<script setup lang="ts">
import Console from './console.vue'
import { type ConfigProps } from './contract'

/**
 * 暴露给宿主的 `./AppPage`：主界面左侧导航栏全页入口（get_sidebar_nav nav_key=main）。
 *
 * 官方文档（MoviePilot-Plugins docs/faq/17-register-plugin-sidebar-nav.md）约定宿主传入
 * `api` / `pluginId` / `navKey`。这里直接渲染数据台壳（mode="data"）；`standalone`
 * 会隐藏弹窗里的「关闭」按钮，并把高度改成占满主内容区。
 */
withDefaults(defineProps<ConfigProps & { navKey?: string }>(), {
  api: () => ({ get: () => Promise.reject(new Error('宿主 api 不可用')), post: () => Promise.reject(new Error('宿主 api 不可用')) }),
  pluginId: '',
  sourcePluginId: '',
  nativeSubscribe: null,
  show_switch: false,
  initialConfig: () => ({}),
  navKey: 'main',
})
</script>

<template>
  <div class="avh-apppage">
    <Console
      mode="data"
      standalone
      :api="api"
      :plugin-id="pluginId"
      :source-plugin-id="sourcePluginId"
      :native-subscribe="nativeSubscribe"
      :show_switch="show_switch"
      :initial-config="initialConfig"
    />
  </div>
</template>

<style scoped>
.avh-apppage {
  padding: 12px 16px 16px;
}

.avh-apppage :deep(.avh-console) {
  height: calc(100dvh - 104px);
  min-height: min(520px, 86vh);
  border-radius: 12px;
}

@media (max-width: 600px) {
  .avh-apppage {
    padding: 8px;
  }

  .avh-apppage :deep(.avh-console) {
    height: calc(100dvh - 80px);
  }
}
</style>
