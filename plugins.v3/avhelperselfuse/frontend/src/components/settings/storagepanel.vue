<script setup lang="ts">
/**
 * 设置台 · 存储与目录（v1.5.0）。
 *
 * 把下载保存与硬链接整理目录改为复用 MoviePilot「设置 → 存储与目录」：
 * - 选择 MP 目录后，下载落到 `<download_path>/<AV 下载子目录>`，
 *   硬链接整理落到 `<library_path>/<AV 整理子目录>`；
 * - 旧手写 `savePath` 与整理库/收件目录原样保留：自动匹配/关闭时继续生效，显式选目录后由推导值接管，开启「高级覆盖」后旧路径重新优先；
 * - 只读宿主目录配置，不修改 MoviePilot 的任何设置。
 *
 * 本栏有自己的「保存存储设置」按钮（`POST plugin/storage`），不随顶条「保存修改」
 * 提交；但 `storageDirty` 参与左栏红点与关闭确认（与外部 BT 源同一模式）。
 */
import { computed, onMounted, ref } from 'vue'
import {
  loadStorage,
  previewStorage,
  saveStorage,
  storageBinding,
  type StorageDraftState,
  storageDirectories,
  storageDirty,
  storageDraft,
  storageLoaded,
  storageLoadError,
  storageLoading,
  storageMediaSource,
  storageReceipt,
  storageRecommended,
  storageSaveError,
  storageSaving,
  subdirIssue,
} from '../../composables/storagedraft'
import { hostToast, type HostToast, type PluginApi } from '../../composables/usepluginapi'

const props = withDefaults(
  defineProps<{
    api?: PluginApi | null
    toast?: unknown
  }>(),
  { api: null },
)

const t = hostToast(props.toast as HostToast | null)

const draft = storageDraft
const directories = storageDirectories
const recommended = storageRecommended
const binding = storageBinding
const mediaSource = storageMediaSource
const loaded = storageLoaded
const loading = storageLoading
const saving = storageSaving
const loadError = storageLoadError
const saveError = storageSaveError
const receipt = storageReceipt
/** 「高级覆盖」折叠区：默认收起，避免旧手写路径干扰首次配置。 */
const advancedOpen = ref(false)

const downloadIssue = computed(() => subdirIssue(draft.value.avDownloadSubdir, 'AV 下载子目录'))
const libraryIssue = computed(() => subdirIssue(draft.value.avLibrarySubdir, 'AV 整理子目录'))

const preview = computed(() => previewStorage(draft.value, directories.value, recommended.value))
const showRecommended = computed(() => draft.value.mpDirectory === 'auto' && !!recommended.value?.selected)

/** 显式绑定且未开启高级覆盖时，推导值就是当前生效值；其余模式区分旧路径与选择后推导。 */
const derivedDownloadLabel = computed(() => (preview.value.mode === 'explicit' ? 'MP 目录推导下载' : '选择该目录后下载'))
const libraryLabel = computed(() => {
  if (preview.value.mode !== 'explicit') return '选择该目录后整理'
  return draft.value.advancedPaths ? 'MP 目录推导整理' : '硬链接整理'
})

const directoryItems = computed(() => {
  const items: Array<{ value: string; title: string }> = [
    { value: 'auto', title: '自动匹配（按现有旧路径推荐，仅推荐不切换）' },
  ]
  for (const dir of directories.value) {
    items.push({ value: dir.value, title: dir.title })
  }
  items.push({ value: 'off', title: '关闭（继续使用旧手写路径）' })
  const current = String(draft.value.mpDirectory || '').trim()
  if (current && !items.some(item => item.value === current)) {
    items.splice(items.length - 1, 0, { value: current, title: `${current}（当前目录已不存在）` })
  }
  return items
})

function patch<K extends keyof StorageDraftState>(key: K, value: StorageDraftState[K]): void {
  draft.value = { ...draft.value, [key]: value }
}

function pickDirectory(value: unknown): void {
  patch('mpDirectory', String(value ?? 'auto').trim() || 'auto')
}

function useRecommended(): void {
  const selected = recommended.value?.selected
  const token = selected?.value || ''
  if (!token) return
  patch('mpDirectory', token)
  t.info(`已选择 ${selected?.label || selected?.title || token}，保存后生效`)
}

async function refresh(): Promise<void> {
  const hadDraft = storageDirty.value
  await loadStorage(props.api, true)
  if (hadDraft && !loadError.value) {
    t.info('已重新读取 MoviePilot 目录，未保存改动已恢复为已保存值')
  }
}

async function save(): Promise<void> {
  if (saving.value) return
  const result = await saveStorage(props.api)
  if (result.ok) {
    t.success(result.message)
    return
  }
  t.warning(result.message)
}

onMounted(() => {
  void loadStorage(props.api)
})
</script>

<template>
  <v-card variant="tonal" class="avh-panel">
    <v-card-item>
      <template #prepend>
        <v-icon icon="mdi-folder-cog-outline" color="primary" />
      </template>
      <v-card-title>存储与目录</v-card-title>
      <v-card-subtitle class="text-caption">
        复用 MoviePilot「设置 → 存储与目录」；只读宿主目录配置，不修改 MoviePilot 设置。
      </v-card-subtitle>
    </v-card-item>

    <v-card-text>
      <v-alert
        v-if="loadError"
        type="warning"
        variant="tonal"
        density="compact"
        class="text-caption mb-3"
      >
        读取存储设置失败：{{ loadError }}
        <v-btn
          size="small"
          variant="text"
          color="warning"
          prepend-icon="mdi-refresh"
          class="ms-2"
          :loading="loading"
          @click="refresh"
        >重试</v-btn>
      </v-alert>

      <div v-if="loading && !loaded" class="text-caption text-medium-emphasis mb-3">
        正在读取 MoviePilot 目录配置…
      </div>

      <template v-else>
        <v-alert
          v-if="binding?.mode === 'explicit' && binding?.error"
          type="warning"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >{{ binding.errorMessage || binding.error }}</v-alert>
        <v-select
          :model-value="draft.mpDirectory"
          :items="directoryItems"
          label="MoviePilot 目录"
          hint="选择后：下载落到该目录的下载侧，硬链接整理落到该目录的媒体库侧"
          persistent-hint
          variant="outlined"
          density="comfortable"
          class="mb-3"
          @update:model-value="pickDirectory"
        />

        <v-alert
          v-if="!directories.length"
          type="info"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >
          没有读到本地 MoviePilot 目录（宿主不可用或未配置本地目录）。可保持「自动匹配」或「关闭」，
          现有旧手写路径继续生效。
        </v-alert>

        <v-alert
          v-if="showRecommended"
          type="info"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >
          按现有旧路径推荐：{{ recommended?.selected?.label || recommended?.selected?.title || '' }}。
          自动匹配只作推荐：已有旧路径保持不变，未配置时才使用推导目录。
          <div v-if="recommended?.downloadDir || recommended?.libraryDir" class="mt-1">
            推导结果（选择该目录后生效）：{{ recommended?.downloadDir || '—' }} → {{ recommended?.libraryDir || '—' }}
          </div>
          <v-btn
            size="small"
            variant="tonal"
            color="primary"
            class="mt-2"
            @click="useRecommended"
          >使用推荐目录</v-btn>
        </v-alert>

        <div class="avh-grid mb-3">
          <v-text-field
            :model-value="draft.avDownloadSubdir"
            label="AV 下载子目录"
            placeholder="成人"
            hint="所选目录下载根下的相对子目录；留空 = 直接用下载根"
            persistent-hint
            variant="outlined"
            density="comfortable"
            :error="!!downloadIssue"
            :error-messages="downloadIssue ? [downloadIssue] : []"
            @update:model-value="(value: any) => patch('avDownloadSubdir', String(value ?? ''))"
          />
          <v-text-field
            :model-value="draft.avLibrarySubdir"
            label="AV 整理子目录"
            placeholder="AV"
            hint="所选目录媒体库根下的相对子目录；留空 = 直接用媒体库根"
            persistent-hint
            variant="outlined"
            density="comfortable"
            :error="!!libraryIssue"
            :error-messages="libraryIssue ? [libraryIssue] : []"
            @update:model-value="(value: any) => patch('avLibrarySubdir', String(value ?? ''))"
          />
        </div>

        <div class="avh-storage-preview mb-3">
          <div class="text-caption text-medium-emphasis mb-1">保存与整理目标</div>
          <div class="avh-storage-preview__row">
            <span class="text-caption text-medium-emphasis">
              {{ preview.mode === 'explicit' && !draft.advancedPaths ? '下载保存' : '当前生效下载' }}
            </span>
            <code>{{ preview.effectiveDownload || '—' }}</code>
          </div>
          <div
            v-if="preview.mode !== 'off' && preview.downloadDir && preview.downloadDir !== preview.effectiveDownload"
            class="avh-storage-preview__row"
          >
            <span class="text-caption text-medium-emphasis">{{ derivedDownloadLabel }}</span>
            <code>{{ preview.downloadDir }}</code>
          </div>
          <div v-if="preview.libraryDir" class="avh-storage-preview__row">
            <span class="text-caption text-medium-emphasis">{{ libraryLabel }}</span>
            <code>{{ preview.libraryDir }}</code>
          </div>
          <div class="text-caption text-medium-emphasis mt-1">
            安全默认不变：硬链接优先、移动关闭、跨盘失败不静默降级；不会因 MoviePilot 目录的整理方式自动开启移动。
          </div>
        </div>

        <v-alert
          v-if="preview.error"
          type="warning"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >{{ preview.error }}</v-alert>
        <v-alert
          v-else-if="preview.note && !showRecommended"
          type="info"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >{{ preview.note }}</v-alert>

        <v-switch
          :model-value="draft.organizerEnabled"
          color="primary"
          hide-details
          inset
          label="启用本地整理队列"
          class="mb-2"
          @update:model-value="(value: any) => patch('organizerEnabled', value === true)"
        />
        <v-switch
          :model-value="draft.autoFromDownloads"
          color="primary"
          hide-details
          inset
          label="下载完成后自动整理"
          hint="默认关闭；开启后只处理能核实归属的完成文件，洗版条目跳过"
          persistent-hint
          class="mb-3"
          @update:model-value="(value: any) => patch('autoFromDownloads', value === true)"
        />

        <div class="mb-3">
          <v-btn
            variant="text"
            size="small"
            :prepend-icon="advancedOpen ? 'mdi-chevron-up' : 'mdi-chevron-down'"
            @click="advancedOpen = !advancedOpen"
          >高级覆盖（旧手写路径）</v-btn>
          <div v-if="advancedOpen" class="avh-storage-advanced mt-2">
            <v-switch
              :model-value="draft.advancedPaths"
              color="primary"
              hide-details
              inset
              label="启用高级覆盖"
              hint="开启后旧保存目录与旧整理目录（非空时）重新优先于 MP 目录推导"
              persistent-hint
              class="mb-3"
              @update:model-value="(value: any) => patch('advancedPaths', value === true)"
            />
            <v-text-field
              :model-value="draft.savePath"
              label="旧下载保存目录"
              placeholder="/vol4/1000/qb下载2/成人"
              hint="旧配置原样保留；显式选择 MP 目录后默认由目录推导，开启高级覆盖时旧路径优先"
              persistent-hint
              variant="outlined"
              density="comfortable"
              clearable
              class="mb-2"
              @update:model-value="(value: any) => patch('savePath', String(value ?? ''))"
            />
            <div class="text-caption text-medium-emphasis">
              关闭高级覆盖时，旧路径仍保存在插件里：自动匹配或关闭 MP 目录绑定时继续生效，
              显式选择 MP 目录后由推导值覆盖（不会写回旧配置）；旧整理库/收件目录同样保留在整理设置中。
            </div>
          </div>
        </div>

        <div class="avh-storage-actions mb-2">
          <v-btn
            color="primary"
            variant="flat"
            prepend-icon="mdi-content-save-outline"
            :loading="saving"
            :disabled="!loaded || saving"
            @click="save"
          >保存存储设置</v-btn>
          <v-btn
            variant="tonal"
            prepend-icon="mdi-refresh"
            :loading="loading"
            @click="refresh"
          >刷新目录</v-btn>
          <span v-if="receipt" class="text-caption text-medium-emphasis">{{ receipt }}</span>
        </div>
        <v-alert
          v-if="saveError"
          type="error"
          variant="tonal"
          density="compact"
          class="text-caption mb-3"
        >{{ saveError }}</v-alert>

        <v-divider class="my-4" />

        <div class="text-subtitle-2 mb-1">媒体识别源（JavDB）</div>
        <div class="text-caption text-medium-emphasis mb-2">
          插件已向 MoviePilot 注册 JavDB 媒体源，并提供识别、搜索、详情、NFO 与图片钩子；
          这些钩子只在来源为 javdb 时生效，不会影响 TMDB 等内置来源。
        </div>
        <ul class="avh-storage-source text-caption text-medium-emphasis mb-2">
          <li>识别来源配置：{{ mediaSource?.recognizeSource || '未读取' }}</li>
          <li>搜索来源配置：{{ mediaSource?.searchSource || '未读取' }}</li>
          <li>「优先使用插件识别」：{{ mediaSource?.pluginFirst ? '已开启' : '未开启' }}</li>
        </ul>
        <div class="text-caption text-medium-emphasis">
          当前 MoviePilot 的通用自动识别默认仍使用其主识别源（TheMovieDb）；插件已注册 JavDB 媒体源与完整钩子，
          在请求中显式指定 javdb，或宿主来源选择支持并包含 javdb 时即可命中。「优先使用插件识别」只控制辅助识别与
          内置识别的先后，不会把主识别源切换成 JavDB。插件内的手动刮削与整理不依赖该开关。
        </div>
      </template>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.avh-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px 16px;
}

.avh-storage-preview {
  padding: 10px 12px;
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
}

.avh-storage-preview__row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}

.avh-storage-preview__row code {
  word-break: break-all;
}

.avh-storage-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.avh-storage-source {
  margin: 0;
  padding-left: 18px;
}

.avh-storage-advanced {
  padding: 4px 0 0 2px;
}
</style>
