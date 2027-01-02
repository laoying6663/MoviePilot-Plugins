/**
 * 侧栏全页入口（v1.6.0）：MoviePilot 官方侧栏导航 API 的插件侧接线。
 *
 * 官方文档（MoviePilot-Plugins docs/faq/17-register-plugin-sidebar-nav.md）：
 * 后端实现 get_sidebar_nav()，前端联邦暴露 ./AppPage（或 ./Page 回退），
 * 宿主传入 api / pluginId / navKey。后端声明本身由 tests/test_avhelper_tags.py 验证。
 */
// @ts-expect-error 前端工程没装 @types/node；vitest 跑在 node 里，这里只需要读文本文件
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const appPageSrc = readFileSync(new URL('../src/components/AppPage.vue', import.meta.url), 'utf8')
const consoleSrc = readFileSync(new URL('../src/components/console.vue', import.meta.url), 'utf8')
const mainSrc = readFileSync(new URL('../src/main.ts', import.meta.url), 'utf8')
const viteSrc = readFileSync(new URL('../vite.config.ts', import.meta.url), 'utf8')

describe('侧栏全页入口接线', () => {
  it('联邦构建暴露 ./AppPage 并在入口导出 AppPage', () => {
    expect(viteSrc).toContain("'./AppPage': './src/components/AppPage.vue'")
    expect(viteSrc).toContain("'./Page': './src/components/page.vue'")
    expect(mainSrc).toContain('export { default as AppPage }')
  })

  it('AppPage 接收宿主 api / pluginId / navKey 并渲染数据台全页', () => {
    expect(appPageSrc).toContain('navKey')
    expect(appPageSrc).toContain('mode="data"')
    expect(appPageSrc).toContain('standalone')
    expect(appPageSrc).toContain(':api="api"')
    expect(appPageSrc).toContain(':plugin-id="pluginId"')
  })

  it('全页模式隐藏弹窗「关闭」按钮并使用独立高度', () => {
    expect(consoleSrc).toContain('avh-console--standalone')
    expect(consoleSrc).toContain('v-if="!standalone"')
    expect(consoleSrc).toContain('height: 100%')
  })
})
