/**
 * 存储与目录草稿（v1.5.0）：纯函数口径 + 草稿加载/保存/脏标记。
 *
 * 与后端 `mpdirs.py` 同口径：子目录只能是相对路径、不得含 `..`；
 * 下载与整理目录重叠要拦截；自动匹配只作推荐不切换旧路径。
 */
import { describe, expect, it, vi } from 'vitest'

import {
  applyStoragePayload,
  joinSubdir,
  loadStorage,
  normalizeSubdirText,
  pathsOverlap,
  previewStorage,
  resetStorageDraft,
  saveStorage,
  storageDirty,
  storageDraft,
  storageLoadError,
  storagePayloadOf,
  storageStateFromPayload,
  storageIssues,
  subdirIssue,
} from '../src/composables/storagedraft'
import type { PluginApi } from '../src/composables/usepluginapi'

const DIRS = [
  {
    value: 'dir:/vol4/1000/qb下载2/download|/vol4/1000/qb下载2/link',
    title: '目录2：/vol4/1000/qb下载2/download → /vol4/1000/qb下载2/link',
    label: '目录2',
    downloadPath: '/vol4/1000/qb下载2/download',
    libraryPath: '/vol4/1000/qb下载2/link',
    transferType: 'link',
  },
]

describe('子目录归一与校验', () => {
  it('去空白、反斜杠转正斜杠，空串保留（表示目录根）', () => {
    expect(normalizeSubdirText('  成人  ')).toBe('成人')
    expect(normalizeSubdirText('AV\\中字')).toBe('AV/中字')
    expect(normalizeSubdirText('')).toBe('')
    expect(normalizeSubdirText(null)).toBe('')
  })

  it('拒绝绝对路径、盘符与 ..，多级目录合法', () => {
    expect(subdirIssue('/abs', 'AV 下载子目录')).toContain('相对子目录')
    expect(subdirIssue('C:/av', 'AV 下载子目录')).toContain('相对子目录')
    expect(subdirIssue('../escape', 'AV 下载子目录')).toContain('非法路径片段')
    expect(subdirIssue('a/../b', 'AV 下载子目录')).toContain('非法路径片段')
    expect(subdirIssue('AV/中字', 'AV 整理子目录')).toBe('')
    expect(subdirIssue('', 'AV 整理子目录')).toBe('')
    expect(subdirIssue('a/b/c/d/e/f/g/h/i', 'AV 整理子目录')).toContain('层级过深')
  })

  it('拼接子目录与路径重叠判断（大小写不敏感）', () => {
    expect(joinSubdir('/vol4/qb/download/', '成人')).toBe('/vol4/qb/download/成人')
    expect(joinSubdir('/vol4/qb/download', '')).toBe('/vol4/qb/download')
    expect(joinSubdir('', '成人')).toBe('')
    expect(pathsOverlap('/A/Download/成人', '/a/download/成人')).toBe(true)
    expect(pathsOverlap('/a/download', '/a/download/成人')).toBe(true)
    expect(pathsOverlap('/a/download/成人', '/a/link/AV')).toBe(false)
  })
})

describe('草稿状态与请求体', () => {
  it('缺键回落默认；off / 关闭 / 空串都归一成 off', () => {
    const base = storageStateFromPayload(null)
    expect(base).toEqual({
      mpDirectory: 'auto',
      avDownloadSubdir: '成人',
      avLibrarySubdir: 'AV',
      advancedPaths: false,
      savePath: '',
      organizerEnabled: true,
      autoFromDownloads: false,
    })
    expect(storageStateFromPayload({ rule: { mpDirectory: 'off' } }).mpDirectory).toBe('off')
    expect(storageStateFromPayload({ rule: { mpDirectory: '关闭' } }).mpDirectory).toBe('off')
    expect(storageStateFromPayload({ rule: { mpDirectory: '' } }).mpDirectory).toBe('off')
    expect(storageStateFromPayload({ rule: { mpDirectory: 'dir:x|y' } }).mpDirectory).toBe('dir:x|y')
  })

  it('保留旧 savePath 与整理开关，提交体只带本面板字段', () => {
    const state = storageStateFromPayload({
      rule: {
        mpDirectory: 'dir:/a/download|/a/link',
        avDownloadSubdir: ' 成人 ',
        avLibrarySubdir: 'AV',
        advancedPaths: 'true',
        savePath: ' /vol4/1000/qb下载2/成人 ',
      } as any,
      organizer: { stored: { enabled: false, auto_from_downloads: '1' } as any },
    })
    expect(state.advancedPaths).toBe(true)
    expect(state.savePath).toBe('/vol4/1000/qb下载2/成人')
    expect(state.organizerEnabled).toBe(false)
    expect(state.autoFromDownloads).toBe(true)
    expect(storagePayloadOf(state)).toEqual({
      mpDirectory: 'dir:/a/download|/a/link',
      avDownloadSubdir: '成人',
      avLibrarySubdir: 'AV',
      advancedPaths: true,
      savePath: '/vol4/1000/qb下载2/成人',
      organizer: { enabled: false, auto_from_downloads: true },
    })
  })

  it('草稿问题汇总两个子目录的校验结果', () => {
    const state = { ...storageStateFromPayload(null), avDownloadSubdir: '/abs', avLibrarySubdir: '..' }
    const issues = storageIssues(state)
    expect(issues).toHaveLength(2)
    expect(issues[0]).toContain('AV 下载子目录')
    expect(issues[1]).toContain('AV 整理子目录')
  })
})

describe('实时预览', () => {
  it('显式选择目录：推导下载与硬链接整理目录', () => {
    const state = { ...storageStateFromPayload(null), mpDirectory: DIRS[0]!.value }
    const preview = previewStorage(state, DIRS)
    expect(preview.mode).toBe('explicit')
    expect(preview.error).toBe('')
    expect(preview.downloadDir).toBe('/vol4/1000/qb下载2/download/成人')
    expect(preview.effectiveDownload).toBe('/vol4/1000/qb下载2/download/成人')
    expect(preview.libraryDir).toBe('/vol4/1000/qb下载2/link/AV')
    expect(preview.note).toBe('')
  })

  it('目录不存在 / 缺路径 / 下载与整理重叠都给出明确错误', () => {
    const missing = previewStorage({ ...storageStateFromPayload(null), mpDirectory: 'dir:nope' }, DIRS)
    expect(missing.mode).toBe('explicit')
    expect(missing.error).toContain('不存在')

    const noLib = previewStorage(
      { ...storageStateFromPayload(null), mpDirectory: 'dir:x' },
      [{ ...DIRS[0]!, value: 'dir:x', libraryPath: '' }],
    )
    expect(noLib.error).toContain('媒体库路径')

    const overlap = previewStorage(
      { ...storageStateFromPayload(null), mpDirectory: 'dir:same', avDownloadSubdir: 'AV', avLibrarySubdir: 'AV' },
      [{ ...DIRS[0]!, value: 'dir:same', downloadPath: '/data/same', libraryPath: '/data/same' }],
    )
    expect(overlap.error).toContain('重叠')
  })

  it('自动匹配只作推荐；关闭时保持旧路径', () => {
    const auto = previewStorage(storageStateFromPayload({ rule: { mpDirectory: 'auto' } }), DIRS, {
      mode: 'auto',
      selected: {
        value: DIRS[0]!.value,
        title: DIRS[0]!.title,
        label: '目录2',
        downloadPath: DIRS[0]!.downloadPath,
        libraryPath: DIRS[0]!.libraryPath,
      },
    })
    expect(auto.mode).toBe('auto')
    expect(auto.downloadDir).toBe('/vol4/1000/qb下载2/download/成人')
    expect(auto.effectiveDownload).toBe('/vol4/1000/qb下载2/download/成人')
    expect(auto.libraryDir).toBe('/vol4/1000/qb下载2/link/AV')
    expect(auto.note).toContain('仅作推荐')

    // 自动匹配下旧 savePath 仍生效：当前生效显示旧路径，推导路径单独展示
    const autoLegacy = previewStorage(
      storageStateFromPayload({ rule: { mpDirectory: 'auto', savePath: '/vol4/1000/qb下载2/成人' } }),
      DIRS,
      {
        mode: 'auto',
        selected: {
          value: DIRS[0]!.value,
          title: DIRS[0]!.title,
          label: '目录2',
          downloadPath: DIRS[0]!.downloadPath,
          libraryPath: DIRS[0]!.libraryPath,
        },
      },
    )
    expect(autoLegacy.effectiveDownload).toBe('/vol4/1000/qb下载2/成人')
    expect(autoLegacy.downloadDir).toBe('/vol4/1000/qb下载2/download/成人')
    expect(autoLegacy.libraryDir).toBe('/vol4/1000/qb下载2/link/AV')

    // 推荐框用实时预览：清空下载子目录后推导到下载根
    const autoCleared = previewStorage(
      { ...storageStateFromPayload({ rule: { mpDirectory: 'auto' } }), avDownloadSubdir: '' },
      DIRS,
      {
        mode: 'auto',
        selected: {
          value: DIRS[0]!.value,
          title: DIRS[0]!.title,
          label: '目录2',
          downloadPath: DIRS[0]!.downloadPath,
          libraryPath: DIRS[0]!.libraryPath,
        },
      },
    )
    expect(autoCleared.downloadDir).toBe('/vol4/1000/qb下载2/download')
    expect(autoCleared.libraryDir).toBe('/vol4/1000/qb下载2/link/AV')

    // 显式选择目录 + 高级覆盖：旧路径重新优先
    const explicitAdvanced = previewStorage(
      {
        ...storageStateFromPayload({ rule: { mpDirectory: DIRS[0]!.value, savePath: '/vol4/1000/qb下载2/成人' } }),
        advancedPaths: true,
      },
      DIRS,
    )
    expect(explicitAdvanced.effectiveDownload).toBe('/vol4/1000/qb下载2/成人')
    expect(explicitAdvanced.downloadDir).toBe('/vol4/1000/qb下载2/download/成人')

    const off = previewStorage(
      storageStateFromPayload({ rule: { mpDirectory: 'off', savePath: '/vol4/1000/qb下载2/成人' } }),
      DIRS,
    )
    expect(off.mode).toBe('off')
    expect(off.effectiveDownload).toBe('/vol4/1000/qb下载2/成人')
    expect(off.note).toContain('旧手写路径')
  })
})

function makeApi(overrides: Partial<PluginApi> = {}): PluginApi {
  return {
    get: vi.fn(async () => ({
      success: true,
      directories: DIRS,
      binding: {
        mode: 'explicit',
        active: true,
        selected: { token: DIRS[0]!.value, label: '目录2', downloadPath: DIRS[0]!.downloadPath, libraryPath: DIRS[0]!.libraryPath },
        downloadDir: '/vol4/1000/qb下载2/download/成人',
        libraryDir: '/vol4/1000/qb下载2/link/AV',
      },
      recommended: { mode: 'auto', selected: null },
      rule: {
        mpDirectory: DIRS[0]!.value,
        avDownloadSubdir: '成人',
        avLibrarySubdir: 'AV',
        advancedPaths: false,
        savePath: '/vol4/1000/qb下载2/成人',
      },
      organizer: {
        stored: { enabled: true, auto_from_downloads: false },
        effective: { enabled: true, auto_from_downloads: false },
      },
      mediaSource: {
        id: 'javdb', name: 'JAVDB', registered: true,
        recognizeSource: 'themoviedb', searchSource: 'themoviedb', scrapSource: 'themoviedb', pluginFirst: false,
      },
    })) as any,
    post: vi.fn(async (_url: string, body: any) => ({
      success: true,
      message: '存储与目录设置已保存',
      ...(body || {}),
      rule: body,
      directories: DIRS,
      binding: { mode: 'explicit', active: true, downloadDir: '/vol4/1000/qb下载2/download/成人', libraryDir: '/vol4/1000/qb下载2/link/AV' },
      organizer: { stored: body?.organizer || {} },
    })) as any,
    ...overrides,
  }
}

describe('草稿加载、保存与脏标记', () => {
  it('加载后不脏；改动变脏；保存提交并回填后恢复干净', async () => {
    const api = makeApi()
    await loadStorage(api, true)
    expect(storageDraft.value.mpDirectory).toBe(DIRS[0]!.value)
    expect(storageDirty.value).toBe(false)

    storageDraft.value = { ...storageDraft.value, avLibrarySubdir: 'AV/中字' }
    expect(storageDirty.value).toBe(true)

    const result = await saveStorage(api)
    expect(result.ok).toBe(true)
    expect(api.post).toHaveBeenCalledWith('plugin/storage', expect.objectContaining({
      mpDirectory: DIRS[0]!.value,
      avLibrarySubdir: 'AV/中字',
      organizer: { enabled: true, auto_from_downloads: false },
    }))
    expect(storageDraft.value.avLibrarySubdir).toBe('AV/中字')
    expect(storageDirty.value).toBe(false)
  })

  it('本地校验失败不提交；后端返回失败保留草稿与脏标记', async () => {
    const api = makeApi()
    await loadStorage(api, true)
    storageDraft.value = { ...storageDraft.value, avDownloadSubdir: '../escape' }
    const bad = await saveStorage(api)
    expect(bad.ok).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
    expect(storageDirty.value).toBe(true)

    const failing = makeApi({
      post: vi.fn(async () => ({ success: false, message: '所选目录不存在' })) as any,
    })
    // 保持一处真实改动（整理子目录与已保存值不同），失败后脏标记必须保留
    storageDraft.value = {
      ...storageDraft.value,
      avDownloadSubdir: '成人',
      avLibrarySubdir: 'AV/中字',
      mpDirectory: DIRS[0]!.value,
    }
    const failed = await saveStorage(failing)
    expect(failed.ok).toBe(false)
    expect(failed.message).toContain('不存在')
    expect(storageDirty.value).toBe(true)

    resetStorageDraft()
    expect(storageDirty.value).toBe(false)
  })

  it('读取失败记录错误并保留可重试', async () => {
    const api = makeApi({ get: vi.fn(async () => { throw new Error('网络断了') }) as any })
    await loadStorage(api, true)
    expect(storageDirty.value).toBe(false)
    applyStoragePayload(null)
  })

  it('外层信封 success:false 且 data:null 时不清空草稿，也不把保存当成功', async () => {
    const good = makeApi()
    await loadStorage(good, true)
    storageDraft.value = { ...storageDraft.value, avLibrarySubdir: 'AV/中字' }
    expect(storageDirty.value).toBe(true)

    const getFail = makeApi({
      get: vi.fn(async () => ({ success: false, data: null, message: '读取失败' })) as any,
    })
    await loadStorage(getFail, true)
    expect(storageLoadError.value).toContain('读取失败')
    expect(storageDraft.value.mpDirectory).toBe(DIRS[0]!.value)
    expect(storageDraft.value.avLibrarySubdir).toBe('AV/中字')
    expect(storageDirty.value).toBe(true)

    const postFail = makeApi({
      post: vi.fn(async () => ({ success: false, data: null, message: '保存失败原因' })) as any,
    })
    const result = await saveStorage(postFail)
    expect(result.ok).toBe(false)
    expect(result.message).toContain('保存失败原因')
    expect(storageDraft.value.avLibrarySubdir).toBe('AV/中字')
    expect(storageDirty.value).toBe(true)

    resetStorageDraft()
    expect(storageDirty.value).toBe(false)
  })
})
