import { createApp } from 'vue'
import AppPage from './AppPage.vue'

const demoApi = {
  get: async () => ({ success: true, data: { keyword: '', total: 0, items: [] } }),
}

createApp(AppPage, {
  api: demoApi,
  pluginId: 'ExploreServicesSelfUse',
  navKey: 'search',
}).mount('#app')
