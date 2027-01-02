/**
 * 下载标签（v1.6.0）：默认 AV、三态归一、脏检查、规则页输入框与保存提交。
 */
import { describe, expect, it, vi } from 'vitest'

import {
  RULE_FALLBACK,
  normalizeTags,
  sameRule,
  toRuleState,
} from '../src/composables/settingsmodel'
import { useSettingsDraft } from '../src/composables/usesettingsdraft'
import ruleSrc from '../src/components/settings/rulepanel.vue?raw'
import type { PluginApi } from '../src/composables/usepluginapi'

function makeApi(overrides: Partial<PluginApi> = {}): PluginApi {
  return {
    get: vi.fn(async (url: string) => {
      if (url === 'plugin/rule') return { success: true, rule: { res: '1080p', minSeeders: 3 } }
      if (url === 'plugin/notices') return { success: true, notices: [] }
      if (url === 'plugin/notify') return { success: true, conf: {}, channels: [], kinds: [] }
      return {}
    }) as any,
    post: vi.fn(async () => ({ success: true })) as any,
    ...overrides,
  }
}

describe('normalizeTags（与后端 tasks.normalize_tags 同口径）', () => {
  it('缺省 / null 回落默认 AV', () => {
    expect(normalizeTags(null)).toBe('AV')
    expect(normalizeTags(undefined)).toBe('AV')
    expect(RULE_FALLBACK.tags).toBe('AV')
  })

  it('逗号与中文逗号分隔，去空白、去空项、去重保序', () => {
    expect(normalizeTags(' AV, 中字 ,AV，4K ')).toBe('AV,中字,4K')
    expect(normalizeTags(['AV', '4K', 'AV'])).toBe('AV,4K')
  })

  it('显式空串 / 纯空白保留为空串（用户主动清空标签）', () => {
    expect(normalizeTags('')).toBe('')
    expect(normalizeTags('   ')).toBe('')
    expect(normalizeTags([])).toBe('')
  })
})

describe('toRuleState / sameRule 的 tags 字段', () => {
  it('旧规则缺 tags 或为 null 时回默认 AV', () => {
    expect(toRuleState({}).tags).toBe('AV')
    expect(toRuleState(null).tags).toBe('AV')
    expect(toRuleState({ tags: null }).tags).toBe('AV')
  })

  it('显式清空保留空串，其余归一化', () => {
    expect(toRuleState({ tags: '' }).tags).toBe('')
    expect(toRuleState({ tags: '   ' }).tags).toBe('')
    expect(toRuleState({ tags: ' AV, 中字 ,AV ' }).tags).toBe('AV,中字')
  })

  it('标签改动算脏；空标签与默认 AV 不等价', () => {
    const base = toRuleState({})
    expect(sameRule(toRuleState({}), base)).toBe(true)
    expect(sameRule({ ...base, tags: 'AV,4K' }, base)).toBe(false)
    const cleared = toRuleState({ tags: '' })
    expect(cleared.tags).toBe('')
    expect(sameRule(cleared, base)).toBe(false)
  })
})

describe('规则页保存标签', () => {
  it('草稿加载旧规则补默认 AV，保存时把 tags 提交给 /rule 并按回执归一', async () => {
    const post = vi.fn(async () => ({ success: true, rule: { tags: 'AV,4K' } })) as any
    const api = makeApi({ post })
    const draft = useSettingsDraft({ api, onSaveHost: vi.fn() })
    await draft.load()
    expect(draft.rule.value?.tags).toBe('AV')
    draft.rule.value!.tags = 'AV, 4K'
    expect(draft.sectionDirty('rule')).toBe(true)
    expect(await draft.save()).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)
    const [url, body] = post.mock.calls[0]
    expect(url).toBe('plugin/rule')
    expect(body.rule.tags).toBe('AV, 4K')
    expect(draft.rule.value?.tags).toBe('AV,4K')
    expect(draft.sectionDirty('rule')).toBe(false)
  })

  it('设置页「下载分类」附近提供标签输入框并说明仅 qBittorrent 生效', () => {
    expect(ruleSrc).toContain('label="下载分类"')
    expect(ruleSrc).toContain('label="下载标签"')
    expect(ruleSrc).toContain("patchText('tags', value)")
    expect(ruleSrc).toContain('qBittorrent')
    expect(ruleSrc).toContain('其他下载器忽略')
  })
})
