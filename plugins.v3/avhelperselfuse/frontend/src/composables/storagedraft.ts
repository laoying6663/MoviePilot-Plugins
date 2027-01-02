/**
 * 设置台「存储与目录」的草稿与纯函数（v1.5.0）。
 *
 * 数据归属：目录绑定字段在插件自管 kv（`global_rule` 的 mpDirectory / avDownloadSubdir /
 * avLibrarySubdir / advancedPaths / savePath）与整理设置（organizer）里，由 `GET/POST
 * plugin/storage` 读写。面板有自己的「保存存储设置」按钮，同时通过 `storageDirty`
 * 参与设置台关闭提示与左栏红点。
 *
 * 状态放模块级：设置台右栏是 `v-else-if` 切换的，切走会卸载面板，模块级草稿保证
 * 「切栏不丢未保存改动」。加载一次后不重复覆盖（除非显式刷新或保存成功回填）。
 */
import { computed, ref } from 'vue'
import { apiMessage, errorText, unwrap, type PluginApi } from './usepluginapi'

export interface StorageDirectory {
  value: string
  title: string
  index?: number
  name?: string
  label?: string
  downloadPath: string
  libraryPath: string
  transferType?: string
}

export interface StorageBinding {
  config?: Record<string, string>
  selected?: StorageDirectory | null
  matchedBy?: string
  mode?: string
  active?: boolean
  downloadRoot?: string
  libraryRoot?: string
  downloadDir?: string
  libraryDir?: string
  transferType?: string
  error?: string
  errorMessage?: string
  warnings?: string[]
}

export interface StorageRuleSnapshot {
  savePath: string
  mpDirectory: string
  avDownloadSubdir: string
  avLibrarySubdir: string
  advancedPaths: boolean
}

export interface StorageOrganizerSnapshot {
  enabled: boolean
  auto_from_downloads: boolean
  library_dir: string
  incoming_dirs: string[]
  incomplete_dirs: string[]
  mode: string
  move_enabled: boolean
  cross_device_policy: string
}

export interface StorageMediaSourceInfo {
  id: string
  name: string
  registered: boolean
  recognizeSource: string
  searchSource: string
  scrapSource: string
  pluginFirst: boolean
}

export interface StoragePayload {
  success?: boolean
  message?: string
  directories?: StorageDirectory[]
  binding?: StorageBinding | null
  recommended?: StorageBinding | null
  rule?: Partial<StorageRuleSnapshot>
  organizer?: {
    stored?: Partial<StorageOrganizerSnapshot>
    effective?: Partial<StorageOrganizerSnapshot>
  }
  mediaSource?: StorageMediaSourceInfo
}

export interface StorageDraftState {
  mpDirectory: string
  avDownloadSubdir: string
  avLibrarySubdir: string
  advancedPaths: boolean
  savePath: string
  organizerEnabled: boolean
  autoFromDownloads: boolean
}

export interface StoragePreview {
  mode: 'explicit' | 'auto' | 'off'
  directory: StorageDirectory | null
  /** 当前真正生效的下载目录（与后端 resolve_save_path 同口径）。 */
  effectiveDownload: string
  downloadDir: string
  libraryDir: string
  error: string
  note: string
}

const DEFAULT_DOWNLOAD_SUBDIR = '成人'
const DEFAULT_LIBRARY_SUBDIR = 'AV'
const ILLEGAL_SEGMENT = /[\x00-\x1f<>:"|?*]/

export function str(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : value === null || value === undefined ? fallback : String(value)
}

export function boolOf(value: unknown, fallback: boolean): boolean {
  if (typeof value === 'boolean') return value
  if (value === 'true' || value === 1 || value === '1') return true
  if (value === 'false' || value === 0 || value === '0') return false
  return fallback
}

/** 子目录输入归一：去首尾空白、反斜杠转正斜杠；空串保留（表示目录根）。 */
export function normalizeSubdirText(value: unknown): string {
  return str(value).trim().replace(/\\/g, '/')
}

/** 子目录校验（与后端 `mpdirs.normalize_subdir` 同口径）；空串 = 没问题。 */
export function subdirIssue(value: unknown, field: string): string {
  const text = normalizeSubdirText(value)
  if (!text) return ''
  if (text.startsWith('/') || /^[A-Za-z]:/.test(text)) return `${field} 必须是相对子目录`
  const parts = text.split('/').map(part => part.trim()).filter(part => part && part !== '.')
  if (parts.length > 8) return `${field} 层级过深`
  if (parts.some(part => part === '..' || ILLEGAL_SEGMENT.test(part))) return `${field} 含非法路径片段`
  return ''
}

/** 目录根 + 相对子目录；根为空返回空串。 */
export function joinSubdir(root: string, subdir: string): string {
  const base = str(root).trim().replace(/\\/g, '/').replace(/\/+$/, '')
  if (!base) return ''
  const sub = normalizeSubdirText(subdir)
  return sub ? `${base}/${sub}` : base
}

function normParts(value: string): string[] {
  const text = str(value).trim().replace(/\\/g, '/').replace(/\/+/g, '/').replace(/\/$/, '')
  return text.toLowerCase().split('/').filter(Boolean)
}

/** 两个路径是否相同或互为父子目录（大小写不敏感，与后端重叠校验同口径）。 */
export function pathsOverlap(left: string, right: string): boolean {
  const a = normParts(left)
  const b = normParts(right)
  if (!a.length || !b.length) return false
  const shorter = Math.min(a.length, b.length)
  for (let i = 0; i < shorter; i += 1) {
    if (a[i] !== b[i]) return false
  }
  return true
}

/** 把 `/storage` 响应归一到草稿状态（缺键用安全默认）。 */
export function storageStateFromPayload(payload: StoragePayload | null | undefined): StorageDraftState {
  const data = (payload || {}) as StoragePayload
  const rule = (data.rule || {}) as Partial<StorageRuleSnapshot>
  const org = ((data.organizer && data.organizer.stored) || {}) as Partial<StorageOrganizerSnapshot>
  const hasDirKey = Object.prototype.hasOwnProperty.call(rule, 'mpDirectory')
  const rawDir = str(rule.mpDirectory, 'auto').trim()
  const off = rawDir.toLowerCase() === 'off' || rawDir === '关闭' || (hasDirKey && rawDir === '')
  return {
    mpDirectory: off ? 'off' : (rawDir || 'auto'),
    avDownloadSubdir: typeof rule.avDownloadSubdir === 'string'
      ? rule.avDownloadSubdir
      : DEFAULT_DOWNLOAD_SUBDIR,
    avLibrarySubdir: typeof rule.avLibrarySubdir === 'string'
      ? rule.avLibrarySubdir
      : DEFAULT_LIBRARY_SUBDIR,
    advancedPaths: boolOf(rule.advancedPaths, false),
    savePath: str(rule.savePath).trim(),
    organizerEnabled: boolOf(org.enabled, true),
    autoFromDownloads: boolOf(org.auto_from_downloads, false),
  }
}

/** 草稿 → `POST /storage` 请求体（只带本面板负责的字段）。 */
export function storagePayloadOf(state: StorageDraftState): Record<string, unknown> {
  return {
    mpDirectory: state.mpDirectory,
    avDownloadSubdir: normalizeSubdirText(state.avDownloadSubdir),
    avLibrarySubdir: normalizeSubdirText(state.avLibrarySubdir),
    advancedPaths: state.advancedPaths === true,
    savePath: str(state.savePath).trim(),
    organizer: {
      enabled: state.organizerEnabled === true,
      auto_from_downloads: state.autoFromDownloads === true,
    },
  }
}

/** 实时预览：按当前草稿选择推导下载保存目录与硬链接整理目录。 */
export function previewStorage(
  state: StorageDraftState,
  directories: StorageDirectory[],
  recommended?: StorageBinding | null,
): StoragePreview {
  const choice = str(state.mpDirectory).trim()
  const downloadSubdir = normalizeSubdirText(state.avDownloadSubdir)
  const librarySubdir = normalizeSubdirText(state.avLibrarySubdir)
  const legacy = str(state.savePath).trim()
  const advanced = state.advancedPaths === true
  if (!choice || choice.toLowerCase() === 'off') {
    return {
      mode: 'off',
      directory: null,
      effectiveDownload: legacy,
      downloadDir: '',
      libraryDir: '',
      error: '',
      note: '已关闭 MP 目录绑定，继续使用旧手写路径。',
    }
  }
  const isAuto = choice.toLowerCase() === 'auto'
  let directory: StorageDirectory | null = null
  if (isAuto) {
    const picked = recommended && recommended.selected ? recommended.selected : null
    if (picked) {
      directory = {
        value: str(picked.value),
        title: str(picked.title, str(picked.label)),
        label: str(picked.label),
        downloadPath: str(picked.downloadPath),
        libraryPath: str(picked.libraryPath),
        transferType: str(picked.transferType),
      }
    }
  } else {
    directory = directories.find(item => item.value === choice) || null
  }
  if (!directory) {
    return {
      mode: isAuto ? 'auto' : 'explicit',
      directory: null,
      effectiveDownload: isAuto ? legacy : (advanced && legacy ? legacy : ''),
      downloadDir: '',
      libraryDir: '',
      error: isAuto ? '' : '所选 MoviePilot 目录不存在或已被修改，请刷新后重新选择',
      note: isAuto ? '未按旧路径匹配到 MoviePilot 目录；现有旧路径保持不变。' : '',
    }
  }
  if (!directory.downloadPath) {
    return {
      mode: isAuto ? 'auto' : 'explicit',
      directory,
      effectiveDownload: isAuto ? legacy : (advanced && legacy ? legacy : ''),
      downloadDir: '',
      libraryDir: '',
      error: '所选 MoviePilot 目录未配置下载路径',
      note: '',
    }
  }
  if (!directory.libraryPath) {
    return {
      mode: isAuto ? 'auto' : 'explicit',
      directory,
      effectiveDownload: isAuto ? legacy : (advanced && legacy ? legacy : ''),
      downloadDir: '',
      libraryDir: '',
      error: '所选 MoviePilot 目录未配置媒体库路径',
      note: '',
    }
  }
  const downloadDir = joinSubdir(directory.downloadPath, downloadSubdir)
  const libraryDir = joinSubdir(directory.libraryPath, librarySubdir)
  if (pathsOverlap(downloadDir, libraryDir)) {
    return {
      mode: isAuto ? 'auto' : 'explicit',
      directory,
      effectiveDownload: isAuto ? legacy : (advanced && legacy ? legacy : ''),
      downloadDir,
      libraryDir,
      error: '推导出的下载目录与整理目录重叠，请调整子目录或更换 MP 目录',
      note: '',
    }
  }
  const effectiveDownload = isAuto ? (legacy || downloadDir) : (advanced && legacy ? legacy : downloadDir)
  return {
    mode: isAuto ? 'auto' : 'explicit',
    directory,
    effectiveDownload,
    downloadDir,
    libraryDir,
    error: '',
    note: isAuto ? '自动匹配仅作推荐；已有旧路径保持不变，未配置时才使用推导目录。' : '',
  }
}

/** 草稿校验：返回可读问题列表，空数组 = 可保存。 */
export function storageIssues(state: StorageDraftState): string[] {
  const issues: string[] = []
  const downloadIssue = subdirIssue(state.avDownloadSubdir, 'AV 下载子目录')
  if (downloadIssue) issues.push(downloadIssue)
  const libraryIssue = subdirIssue(state.avLibrarySubdir, 'AV 整理子目录')
  if (libraryIssue) issues.push(libraryIssue)
  return issues
}

const directories = ref<StorageDirectory[]>([])
const binding = ref<StorageBinding | null>(null)
const recommended = ref<StorageBinding | null>(null)
const organizerStored = ref<Partial<StorageOrganizerSnapshot>>({})
const mediaSource = ref<StorageMediaSourceInfo | null>(null)
const draft = ref<StorageDraftState>(storageStateFromPayload(null))
const savedJson = ref(JSON.stringify(storagePayloadOf(draft.value)))
const loaded = ref(false)
const loading = ref(false)
const saving = ref(false)
const loadError = ref('')
const saveError = ref('')
const receipt = ref('')

function normalizeDirectories(raw: unknown): StorageDirectory[] {
  if (!Array.isArray(raw)) return []
  const out: StorageDirectory[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const row = item as Record<string, unknown>
    const value = str(row.value).trim()
    if (!value) continue
    out.push({
      value,
      title: str(row.title, str(row.label, value)),
      index: typeof row.index === 'number' ? row.index : undefined,
      name: str(row.name),
      label: str(row.label),
      downloadPath: str(row.downloadPath),
      libraryPath: str(row.libraryPath),
      transferType: str(row.transferType),
    })
  }
  return out
}

function normalizeBinding(raw: unknown): StorageBinding | null {
  if (!raw || typeof raw !== 'object') return null
  const row = raw as Record<string, unknown>
  const selectedRaw = row.selected && typeof row.selected === 'object'
    ? (row.selected as Record<string, unknown>)
    : null
  return {
    config: (row.config && typeof row.config === 'object') ? row.config as Record<string, string> : {},
    selected: selectedRaw
      ? {
          value: str(selectedRaw.value || selectedRaw.token),
          title: str(selectedRaw.title, str(selectedRaw.label)),
          label: str(selectedRaw.label),
          name: str(selectedRaw.name),
          downloadPath: str(selectedRaw.downloadPath),
          libraryPath: str(selectedRaw.libraryPath),
          transferType: str(selectedRaw.transferType),
        }
      : null,
    matchedBy: str(row.matchedBy),
    mode: str(row.mode),
    active: row.active === true,
    downloadRoot: str(row.downloadRoot),
    libraryRoot: str(row.libraryRoot),
    downloadDir: str(row.downloadDir),
    libraryDir: str(row.libraryDir),
    transferType: str(row.transferType),
    error: str(row.error),
    errorMessage: str(row.errorMessage),
    warnings: Array.isArray(row.warnings) ? row.warnings.map(item => str(item)).filter(Boolean) : [],
  }
}

function normalizeMediaSource(raw: unknown): StorageMediaSourceInfo | null {
  if (!raw || typeof raw !== 'object') return null
  const row = raw as Record<string, unknown>
  return {
    id: str(row.id, 'javdb'),
    name: str(row.name, 'JAVDB'),
    registered: row.registered !== false,
    recognizeSource: str(row.recognizeSource),
    searchSource: str(row.searchSource),
    scrapSource: str(row.scrapSource),
    pluginFirst: row.pluginFirst === true,
  }
}

/** 用后端回包重填草稿与只读清单（加载 / 保存成功后调用）。 */
export function applyStoragePayload(payload: StoragePayload | null | undefined): void {
  const data = (payload || {}) as StoragePayload
  directories.value = normalizeDirectories(data.directories)
  binding.value = normalizeBinding(data.binding)
  recommended.value = normalizeBinding(data.recommended)
  organizerStored.value = (data.organizer && data.organizer.stored) || {}
  mediaSource.value = normalizeMediaSource(data.mediaSource)
  draft.value = storageStateFromPayload(data)
  savedJson.value = JSON.stringify(storagePayloadOf(draft.value))
  loaded.value = true
  loadError.value = ''
}

/** 丢弃未保存改动，回到上次落库的草稿。 */
export function resetStorageDraft(): void {
  let parsed: StorageDraftState
  try {
    const raw = JSON.parse(savedJson.value) as Record<string, unknown>
    const org = (raw.organizer || {}) as Record<string, unknown>
    parsed = {
      mpDirectory: str(raw.mpDirectory, 'auto'),
      avDownloadSubdir: typeof raw.avDownloadSubdir === 'string' ? raw.avDownloadSubdir : DEFAULT_DOWNLOAD_SUBDIR,
      avLibrarySubdir: typeof raw.avLibrarySubdir === 'string' ? raw.avLibrarySubdir : DEFAULT_LIBRARY_SUBDIR,
      advancedPaths: raw.advancedPaths === true,
      savePath: str(raw.savePath),
      organizerEnabled: boolOf(org.enabled, true),
      autoFromDownloads: boolOf(org.auto_from_downloads, false),
    }
  } catch {
    parsed = storageStateFromPayload(null)
  }
  draft.value = parsed
  saveError.value = ''
  receipt.value = ''
}

/** 宿主信封或裸回包是否表示失败；`{success:false, data:null}` 不能先拆包再判断。 */
function responseFailed(raw: unknown): boolean {
  return !!raw && typeof raw === 'object' && (raw as Record<string, unknown>).success === false
}

/** 读一次 `GET plugin/storage`；已加载过直接返回（切栏不覆盖未保存草稿）。 */
export async function loadStorage(api: PluginApi | null | undefined, force = false): Promise<void> {
  if (!api || typeof api.get !== 'function') return
  if (loaded.value && !force) return
  loading.value = true
  loadError.value = ''
  try {
    const raw: any = await api.get('plugin/storage')
    const payload: any = unwrap<any>(raw) || {}
    if (responseFailed(raw) || payload.success === false) {
      loadError.value = apiMessage(raw) || apiMessage(payload) || '读取存储设置失败'
      return
    }
    applyStoragePayload(payload as StoragePayload)
  } catch (err) {
    loadError.value = errorText(err)
  } finally {
    loading.value = false
  }
}

export interface StorageSaveResult {
  ok: boolean
  message: string
}

/** 保存存储设置：先做本地子目录/重叠校验，再提交 `POST plugin/storage`。 */
export async function saveStorage(api: PluginApi | null | undefined): Promise<StorageSaveResult> {
  if (!api || typeof api.post !== 'function') {
    return { ok: false, message: '宿主 api 不可用' }
  }
  if (saving.value) return { ok: false, message: '正在保存' }
  const state = draft.value
  const issues = storageIssues(state)
  if (issues.length) {
    saveError.value = issues.join('；')
    return { ok: false, message: saveError.value }
  }
  const preview = previewStorage(state, directories.value, recommended.value)
  if (preview.error && preview.mode === 'explicit' && !state.advancedPaths) {
    saveError.value = preview.error
    return { ok: false, message: preview.error }
  }
  saving.value = true
  saveError.value = ''
  receipt.value = '保存中'
  try {
    const raw: any = await api.post('plugin/storage', storagePayloadOf(state))
    const payload = (unwrap<any>(raw) || {}) as StoragePayload & Record<string, unknown>
    if (responseFailed(raw) || payload.success === false) {
      saveError.value = apiMessage(raw) || apiMessage(payload) || '保存失败'
      receipt.value = '保存失败'
      return { ok: false, message: saveError.value }
    }
    applyStoragePayload(payload)
    receipt.value = '已保存'
    return { ok: true, message: str(payload.message, '存储与目录设置已保存') }
  } catch (err) {
    saveError.value = errorText(err)
    receipt.value = '保存失败'
    return { ok: false, message: saveError.value }
  } finally {
    saving.value = false
  }
}

/** 草稿与已保存的是否不同（含只改了子目录/开关）。 */
export const storageDirty = computed(
  () => JSON.stringify(storagePayloadOf(draft.value)) !== savedJson.value,
)

export const storageDirectories = directories
export const storageBinding = binding
export const storageRecommended = recommended
export const storageOrganizerStored = organizerStored
export const storageMediaSource = mediaSource
export const storageDraft = draft
export const storageLoaded = loaded
export const storageLoading = loading
export const storageSaving = saving
export const storageLoadError = loadError
export const storageSaveError = saveError
export const storageReceipt = receipt
