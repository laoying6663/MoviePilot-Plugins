<script setup>
import { computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
  navKey: { type: String, default: 'search' },
  hostSdk: { type: Object, default: null },
})

// 与宿主探索页一致：内置来源仅展示这五类，其余来源全部来自 discover/source
const BUILTIN_DISCOVER_ORDER = ['themoviedb', 'douban', 'bangumi', 'anilist', 'musicbrainz']
const SOURCE_META_FALLBACK = {
  themoviedb: { label: 'TheMovieDb', color: '#01b4e4', text: '#ffffff' },
  douban: { label: '豆瓣', color: '#2d963d', text: '#ffffff' },
  bangumi: { label: 'Bangumi', color: '#f09199', text: '#3b1d1d' },
  anilist: { label: 'AniList', color: '#02a9ff', text: '#ffffff' },
  musicbrainz: { label: 'MusicBrainz', color: '#ba478f', text: '#ffffff' },
  imdb: { label: 'IMDb', color: '#f5c518', text: '#1a1a1a' },
  tvdb: { label: 'TVDB', color: '#4fc3f7', text: '#102027' },
  tencentvideo: { label: '腾讯视频', color: '#ff7a00', text: '#ffffff' },
  bilibili: { label: '哔哩哔哩', color: '#00aeec', text: '#ffffff' },
  cctv: { label: 'CCTV', color: '#d9262c', text: '#ffffff' },
  mangguo: { label: '芒果TV', color: '#ff5f00', text: '#ffffff' },
  bangumidaily: { label: 'Bangumi每日放送', color: '#f09199', text: '#3b1d1d' },
  migu: { label: '咪咕视频', color: '#0090ff', text: '#ffffff' },
  iqiyi: { label: '爱奇艺', color: '#00be06', text: '#ffffff' },
}
const MUSIC_MODE_OPTIONS = [
  { value: 'chart', label: '热门榜单' },
  { value: 'fresh', label: '新发行' },
]
const MUSIC_ENTITY_OPTIONS = [
  { value: 'recording', label: '热门单曲' },
  { value: 'album', label: '热门专辑' },
]
const MUSIC_RANGE_OPTIONS = [
  { value: 'this_week', label: '本周' },
  { value: 'this_month', label: '本月' },
  { value: 'this_year', label: '今年' },
  { value: 'week', label: '过去一周' },
  { value: 'month', label: '过去一月' },
  { value: 'quarter', label: '过去一季' },
  { value: 'half_yearly', label: '过去半年' },
  { value: 'year', label: '过去一年' },
  { value: 'all_time', label: '全部时间' },
]
const MUSIC_CHART_SORTS = [
  { value: 'listen_count.desc', label: '收听最多' },
  { value: 'listen_count.asc', label: '收听最少' },
]
const MUSIC_FRESH_SORTS = [
  { value: 'release_date', label: '发布日期' },
  { value: 'artist_credit_name', label: '艺人' },
  { value: 'release_name', label: '发行名称' },
]
const MUSIC_SCOPE_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'past', label: '已发行' },
  { value: 'future', label: '即将发行' },
]
const MUSIC_DAYS_OPTIONS = [7, 14, 30, 60, 90].map(days => ({ value: days, label: `${days} 天` }))
const MUSIC_COVER_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'with_cover', label: '仅有封面' },
]

const MOVIE_GENRES = [
  { id: 12, label: '冒险' },
  { id: 14, label: '奇幻' },
  { id: 16, label: '动画' },
  { id: 18, label: '剧情' },
  { id: 27, label: '恐怖' },
  { id: 28, label: '动作' },
  { id: 35, label: '喜剧' },
  { id: 36, label: '历史' },
  { id: 37, label: '西部' },
  { id: 53, label: '惊悚' },
  { id: 80, label: '犯罪' },
  { id: 99, label: '纪录片' },
  { id: 878, label: '科幻' },
  { id: 9648, label: '悬疑' },
  { id: 10402, label: '音乐' },
  { id: 10749, label: '爱情' },
  { id: 10751, label: '家庭' },
  { id: 10752, label: '战争' },
  { id: 10770, label: '电视电影' },
]
const TV_GENRES = [
  { id: 10759, label: '动作冒险' },
  { id: 16, label: '动画' },
  { id: 35, label: '喜剧' },
  { id: 80, label: '犯罪' },
  { id: 99, label: '纪录片' },
  { id: 18, label: '剧情' },
  { id: 10751, label: '家庭' },
  { id: 10762, label: '儿童' },
  { id: 9648, label: '悬疑' },
  { id: 10763, label: '新闻' },
  { id: 10764, label: '真人秀' },
  { id: 10765, label: '科幻奇幻' },
  { id: 10766, label: '肥皂剧' },
  { id: 10767, label: '脱口秀' },
  { id: 10768, label: '战争政治' },
  { id: 37, label: '西部' },
]
const MOVIE_SORTS = [
  { value: 'popularity.desc', label: '热度降序' },
  { value: 'popularity.asc', label: '热度升序' },
  { value: 'release_date.desc', label: '上映日期降序' },
  { value: 'release_date.asc', label: '上映日期升序' },
  { value: 'vote_average.desc', label: '评分降序' },
  { value: 'vote_average.asc', label: '评分升序' },
]
const TV_SORTS = [
  { value: 'popularity.desc', label: '热度降序' },
  { value: 'popularity.asc', label: '热度升序' },
  { value: 'first_air_date.desc', label: '首播日期降序' },
  { value: 'first_air_date.asc', label: '首播日期升序' },
  { value: 'vote_average.desc', label: '评分降序' },
  { value: 'vote_average.asc', label: '评分升序' },
]
const LANGUAGE_OPTIONS = [
  { code: 'zh', label: '中文' },
  { code: 'en', label: '英语' },
  { code: 'ja', label: '日语' },
  { code: 'ko', label: '韩语' },
  { code: 'fr', label: '法语' },
  { code: 'de', label: '德语' },
  { code: 'es', label: '西班牙语' },
  { code: 'it', label: '意大利语' },
  { code: 'ru', label: '俄语' },
  { code: 'pt', label: '葡萄牙语' },
  { code: 'ar', label: '阿拉伯语' },
  { code: 'hi', label: '印地语' },
  { code: 'th', label: '泰语' },
]

const CURRENT_YEAR = new Date().getFullYear()
const TUTORIAL_URL = 'https://github.com/laoying6663/MoviePilot-Plugins/blob/main/plugins.v3/exploreservicesselfuse/README.md'
const DOUBAN_GENRES = ['喜剧', '爱情', '动作', '科幻', '动画', '悬疑', '犯罪', '惊悚', '冒险', '音乐', '历史', '奇幻', '恐怖', '战争', '传记', '歌舞', '武侠', '情色', '灾难', '西部', '纪录片', '短片'].map(value => ({ value, label: value }))
const DOUBAN_ZONES = ['华语', '欧美', '韩国', '日本', '中国大陆', '美国', '中国香港', '中国台湾', '英国', '法国', '德国', '意大利', '西班牙', '印度', '泰国', '俄罗斯', '加拿大', '澳大利亚', '爱尔兰', '瑞典', '巴西', '丹麦'].map(value => ({ value, label: value }))
const DOUBAN_SORTS = [
  { value: 'U', label: '综合排序' },
  { value: 'R', label: '首播时间' },
  { value: 'T', label: '近期热度' },
  { value: 'S', label: '高分优先' },
]
const DOUBAN_YEARS = [
  ...Array.from({ length: 6 }, (_, index) => CURRENT_YEAR - index).map(value => ({ value: String(value), label: String(value) })),
  ...[['2020年代', '2020年代'], ['2010年代', '2010年代'], ['2000年代', '2000年代'], ['90年代', '90年代'], ['80年代', '80年代'], ['70年代', '70年代'], ['60年代', '60年代']].map(([value, label]) => ({ value, label })),
]
const BANGUMI_CATS = [
  { value: '', label: '全部' },
  { value: '0', label: '其他' },
  { value: '1', label: 'TV' },
  { value: '2', label: 'OVA' },
  { value: '3', label: 'Movie' },
  { value: '5', label: 'WEB' },
]
const BANGUMI_SORTS = [
  { value: 'rank', label: '排名' },
  { value: 'date', label: '日期' },
]
const BANGUMI_YEARS = [
  { value: '', label: '全部' },
  ...Array.from({ length: 10 }, (_, index) => CURRENT_YEAR - index).map(value => ({ value: String(value), label: String(value) })),
]
const ANILIST_SORTS = [
  { value: 'POPULARITY_DESC', label: '热门优先' },
  { value: 'TRENDING_DESC', label: '趋势优先' },
  { value: 'SCORE_DESC', label: '评分优先' },
  { value: 'START_DATE_DESC', label: '最新开播' },
]
const ANILIST_FORMATS = [
  { value: '', label: '全部' },
  { value: 'TV', label: 'TV' },
  { value: 'TV_SHORT', label: '短篇 TV' },
  { value: 'MOVIE', label: '剧场版' },
  { value: 'OVA', label: 'OVA' },
  { value: 'ONA', label: 'ONA' },
  { value: 'SPECIAL', label: '特别篇' },
  { value: 'MUSIC', label: '音乐' },
]
const ANILIST_GENRES = [
  ['Action', '动作'], ['Adventure', '冒险'], ['Comedy', '喜剧'], ['Drama', '剧情'],
  ['Fantasy', '奇幻'], ['Horror', '恐怖'], ['Mahou Shoujo', '魔法少女'], ['Mecha', '机甲'],
  ['Music', '音乐'], ['Mystery', '悬疑'], ['Psychological', '心理'], ['Romance', '爱情'],
  ['Sci-Fi', '科幻'], ['Slice of Life', '日常'], ['Sports', '运动'], ['Supernatural', '超自然'],
  ['Thriller', '惊悚'],
].map(([value, label]) => ({ value, label }))
ANILIST_GENRES.unshift({ value: '', label: '全部' })
const ANILIST_SEASONS = [
  { value: '', label: '全部' },
  { value: 'WINTER', label: '冬季' },
  { value: 'SPRING', label: '春季' },
  { value: 'SUMMER', label: '夏季' },
  { value: 'FALL', label: '秋季' },
]
const ANILIST_STATUSES = [
  { value: '', label: '全部' },
  { value: 'RELEASING', label: '连载中' },
  { value: 'FINISHED', label: '已完结' },
  { value: 'NOT_YET_RELEASED', label: '未播出' },
]
const ANILIST_COUNTRIES = [
  { value: '', label: '全部' },
  { value: 'JP', label: '日本' },
  { value: 'CN', label: '中国大陆' },
  { value: 'KR', label: '韩国' },
  { value: 'TW', label: '中国台湾' },
]
const ANILIST_YEARS = [
  { value: '', label: '全部' },
  ...Array.from({ length: 15 }, (_, index) => CURRENT_YEAR - index).map(value => ({ value, label: String(value) })),
]

const HEART_FILLED_PATH = 'M12,21.35L10.55,20.03C5.4,15.36 2,12.27 2,8.5C2,5.41 4.42,3 7.5,3C9.24,3 10.91,3.81 12,5.08C13.09,3.81 14.76,3 16.5,3C19.58,3 22,5.41 22,8.5C22,12.27 18.6,15.36 13.45,20.03L12,21.35Z'
const HEART_OUTLINE_PATH = 'M12.1,18.55L12,18.65L11.89,18.55C7.14,14.24 4,11.39 4,8.5C4,6.5 5.5,5 7.5,5C9.04,5 10.54,6 11.07,7.36H12.93C13.46,6 14.96,5 16.5,5C18.5,5 20,6.5 20,8.5C20,11.39 16.86,14.24 12.1,18.55M16.5,3C14.76,3 13.09,3.81 12,5.08C10.91,3.81 9.24,3 7.5,3C4.42,3 2,5.41 2,8.5C2,12.27 5.4,15.36 10.55,20.03L12,21.35L13.45,20.03C18.6,15.36 22,12.27 22,8.5C22,5.41 19.58,3 16.5,3Z'
const MAGNIFY_PATH = 'M9.5,3A6.5,6.5 0 0,1 16,9.5C16,11.11 15.41,12.59 14.44,13.73L14.71,14H15.5L20.5,19L19,20.5L14,15.5V14.71L13.73,14.44C12.59,15.41 11.11,16 9.5,16A6.5,6.5 0 0,1 3,9.5A6.5,6.5 0 0,1 9.5,3M9.5,5C7,5 5,7 5,9.5C5,12 7,14 9.5,14C12,14 14,12 14,9.5C14,7 12,5 9.5,5Z'
const ALERT_CIRCLE_PATH = 'M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z'
const MOVIE_PATH = 'M20,4H4A2,2 0 0,0 2,6V18A2,2 0 0,0 4,20H20A2,2 0 0,0 22,18V6A2,2 0 0,0 20,4M20,18H4V6H20V18M8,8V16L13,12L8,8Z'

const injectedSdk = inject('moviepilot:sdk', null)
const sdk = computed(() => props.hostSdk || injectedSdk)
const canOpenDetail = computed(() => Boolean(sdk.value?.media && typeof sdk.value.media.detail === 'function'))
const canSearchResources = computed(() => Boolean(sdk.value?.resources && typeof sdk.value.resources.search === 'function'))
const canSubscribe = computed(() => Boolean(sdk.value?.subscriptions && typeof sdk.value.subscriptions.create === 'function'))

const keyword = ref('')
// 来源为单选，默认 TheMovieDb；空字符串表示全部来源
const selectedSource = ref('themoviedb')
const pageRef = ref(null)
const loadMoreSentinel = ref(null)
const sourceOptions = ref(
  BUILTIN_DISCOVER_ORDER.map(value => ({
    value,
    ...SOURCE_META_FALLBACK[value],
  })),
)
const extraSources = ref([])
let extraSourcesPromise = null
let extraSourcesRefreshAt = 0
let sourceCatalog = []
const EXTRA_SOURCE_PREFIXES = new Set(['tencentvideo', 'bilibili', 'cctv', 'mangguo', 'bangumidaily', 'migu', 'iqiyi'])
const BUILTIN_BROWSE_SOURCES = new Set(['themoviedb', 'douban', 'bangumi', 'anilist', 'musicbrainz'])
const BROWSE_TAGS = {
  themoviedb: 'TheMovieDb 热门',
  douban: '豆瓣默认片单',
  bangumi: 'Bangumi 默认片单',
  anilist: 'AniList 热门',
  musicbrainz: 'MusicBrainz 热门榜单',
  tencentvideo: '腾讯视频片单',
  bilibili: '哔哩哔哩片单',
  cctv: 'CCTV 片单',
  mangguo: '芒果TV 片单',
  bangumidaily: 'Bangumi每日放送',
  migu: '咪咕视频片单',
  iqiyi: '爱奇艺片单',
}
const loading = ref(false)
const searched = ref(false)
const errorMessage = ref('')
const results = ref([])
const total = ref(0)
const activeGroup = ref(null)
const feedback = ref('')
const brokenPosters = ref(new Set())
const posterRetries = ref({})
const posterRetryTimers = new Map()
const MAX_POSTER_RETRIES = 3
const libraryStatus = ref({})
const subscribingKeys = ref(new Set())
const siteDialogOpen = ref(false)
const siteDialogGroup = ref(null)
const siteDialogSites = ref([])
const siteDialogSelectedIds = ref([])

// 探索同款筛选条件
const filterType = ref('movies')
const sortBy = ref('popularity.desc')
const filterGenre = ref('')
const filterLanguage = ref('')
const minScore = ref(0)
const minVotes = ref(10)
const isSearchResult = ref(false)
const browsePage = ref(1)
const browseHasMore = ref(false)

const doubanState = reactive({ type: 'movies', sort: 'U', category: '', zone: '', year: '' })
const bangumiState = reactive({ cat: '', sort: 'rank', year: '' })
const anilistState = reactive({
  sort: 'POPULARITY_DESC',
  format: '',
  genre: '',
  season: '',
  season_year: '',
  status: '',
  country: '',
})
const musicState = reactive({
  mode: 'chart',
  entity: 'album',
  range_name: 'this_month',
  sort_by: 'listen_count.desc',
  fresh_sort: 'release_date',
  fresh_scope: 'all',
  days: 14,
  cover: 'all',
})
const extraFilterModels = reactive({})
const extraSourceDefaults = reactive({})

let requestSeq = 0
let statusSeq = 0
let disposed = false
let loadingStatuses = false
const pendingStatuses = new Map()
const failedBrowseStatuses = new Map()
const activeStatuses = new Set()
const unavailableSources = ref([])
let browseSeq = 0
const browseKeys = new Set()
let siteLookupSeq = 0
let detailOpenSeq = 0
let browseResetInFlight = false
let searchInFlight = false
let browseLoadFailed = false
let loadMoreObserver = null
const scrollSnapshot = { windowY: 0, containerTop: null }
let scrollContainerEl
let applyScrollTimer = null
const AUTO_LOAD_MARGIN = 600
const STATE_STORAGE_PREFIX = 'mp-explore-services-selfuse:v1'
const DOCUMENT_MARKER_KEY = '__mp_explore_services_selfuse_doc__'
// 仅跨同一文档内的路由切换保存。复用结果数组，避免翻页或返回时序列化整份媒体信息。
const isFirstMountInDocument = typeof window !== 'undefined' && !(window[DOCUMENT_MARKER_KEY] instanceof Map)
if (isFirstMountInDocument) window[DOCUMENT_MARKER_KEY] = new Map()
const pageStates = typeof window !== 'undefined' ? window[DOCUMENT_MARKER_KEY] : new Map()
const statusOverrides = new Map()
const siteCache = new Map()
const siteRequests = new Map()
let selectedSiteIdsCache = null
let selectedSiteIdsPromise = null

const browseTag = computed(() => {
  const source = selectedSource.value || 'themoviedb'
  if (source === 'musicbrainz') {
    return musicState.mode === 'fresh' ? 'MusicBrainz 新发行' : 'MusicBrainz 热门榜单'
  }
  return BROWSE_TAGS[source] || `${sourceMeta(source).label} 默认片单`
})

const musicFilterGroups = computed(() => {
  const groups = [{ key: 'mode', label: '模式', options: MUSIC_MODE_OPTIONS }]
  if (musicState.mode === 'fresh') {
    groups.push(
      { key: 'fresh_sort', label: '排序', options: MUSIC_FRESH_SORTS },
      { key: 'fresh_scope', label: '范围', options: MUSIC_SCOPE_OPTIONS },
      { key: 'days', label: '天数', options: MUSIC_DAYS_OPTIONS },
    )
  } else {
    groups.push(
      { key: 'entity', label: '榜单', options: MUSIC_ENTITY_OPTIONS },
      { key: 'range_name', label: '周期', options: MUSIC_RANGE_OPTIONS },
      { key: 'sort_by', label: '排序', options: MUSIC_CHART_SORTS },
    )
  }
  groups.push({ key: 'cover', label: '封面', options: MUSIC_COVER_OPTIONS })
  return groups
})

const currentGenreOptions = computed(() => (filterType.value === 'tvs' ? TV_GENRES : MOVIE_GENRES))
const currentSortOptions = computed(() => (filterType.value === 'tvs' ? TV_SORTS : MOVIE_SORTS))

const showTmdbFilters = computed(() =>
  !selectedSource.value || selectedSource.value === 'themoviedb'
  || (isSearchResult.value && selectedSource.value !== 'musicbrainz'),
)

const siteDialogAllSelected = computed(() =>
  siteDialogSites.value.length > 0
  && siteDialogSelectedIds.value.length >= siteDialogSites.value.length,
)

function findExtraSource(source, list = extraSources.value) {
  const target = String(source || '').toLowerCase()
  if (!target) return null
  return (list || []).find(item => {
    const candidates = [item?.mediaid_prefix, item?.media_source, item?.name]
      .map(value => String(value || '').trim().toLowerCase())
    return candidates.includes(target)
  }) || null
}

const isExtraSelected = computed(() => {
  const source = selectedSource.value
  if (!source || BUILTIN_BROWSE_SOURCES.has(source)) return false
  return EXTRA_SOURCE_PREFIXES.has(source) || Boolean(findExtraSource(source))
})

const currentExtraSource = computed(() => {
  const source = selectedSource.value
  if (!source || BUILTIN_BROWSE_SOURCES.has(source)) return null
  return findExtraSource(source) || null
})

// 将探索源返回的 filter_ui 展开为标签 + 胶囊组，供插件页面直接渲染
function extractLabelText(node) {
  if (!node || typeof node !== 'object') return ''
  if (node.component === 'VLabel') return String(node.text ?? node.props?.text ?? '')
  for (const child of Array.isArray(node.content) ? node.content : []) {
    const text = extractLabelText(child)
    if (text) return text
  }
  return ''
}

function evaluateShowExpression(expression, model) {
  if (!expression) return true
  const cleaned = String(expression).trim().replace(/^\{\{/, '').replace(/\}\}$/, '').trim()
  if (!cleaned) return true
  return cleaned.split('||').some(part => {
    const match = part.trim().match(/^([A-Za-z_]\w*)\s*==\s*['"]([^'"]*)['"]$/)
    if (!match) return true
    return String(model?.[match[1]] ?? '') === match[2]
  })
}

function normalizeFilterUi(ui, model) {
  const rows = []
  const visit = node => {
    if (!node) return
    if (Array.isArray(node)) {
      node.forEach(visit)
      return
    }
    if (typeof node !== 'object' || node.component === 'VChipGroup') return
    const children = Array.isArray(node.content) ? node.content : []
    const chipGroup = children.find(child => child && child.component === 'VChipGroup')
    const switchNode = children.find(child => child && child.component === 'VSwitch')
    const sliderNode = children.find(child => child && child.component === 'VSlider')
    if (chipGroup || switchNode || sliderNode) {
      if (!evaluateShowExpression(node.props?.show, model)) return
      const label = extractLabelText(node)
      if (chipGroup) {
        const modelName = chipGroup.props?.model
        const chips = (chipGroup.content || [])
          .filter(chip => chip && chip.component === 'VChip')
          .map(chip => ({
            value: chip.props?.value,
            text: chip.text ?? chip.props?.text ?? '',
          }))
        if (modelName && chips.length) rows.push({ type: 'chips', label, model: modelName, chips })
        return
      }
      const switchModel = switchNode?.props?.model
      const sliderProps = sliderNode?.props
      if (switchModel || sliderProps?.model) {
        rows.push({
          type: 'control',
          label,
          switch: switchModel
            ? {
                model: switchModel,
                label: switchNode?.props?.label ?? switchNode?.props?.text ?? '启用',
              }
            : null,
          slider: sliderProps?.model
            ? {
                model: sliderProps.model,
                min: Number(sliderProps.min ?? 0),
                max: Number(sliderProps.max ?? 10),
                step: Number(sliderProps.step ?? 1),
              }
            : null,
        })
      }
      return
    }
    children.forEach(visit)
  }
  visit(ui)
  return rows
}

const currentExtraFilterRows = computed(() => {
  const sourceInfo = currentExtraSource.value
  if (!sourceInfo) return []
  return normalizeFilterUi(sourceInfo.filter_ui || [], extraFilterModels[selectedSource.value] || {})
})

const builtinSourceFilterGroups = computed(() => {
  const source = selectedSource.value
  if (source === 'douban') {
    return [
      {
        key: 'type',
        label: '类型',
        mandatory: true,
        options: [
          { value: 'movies', label: '电影' },
          { value: 'tvs', label: '电视剧' },
        ],
      },
      { key: 'sort', label: '排序', mandatory: true, options: DOUBAN_SORTS },
      { key: 'category', label: '风格', options: [{ value: '', label: '全部' }, ...DOUBAN_GENRES] },
      { key: 'zone', label: '地区', options: [{ value: '', label: '全部' }, ...DOUBAN_ZONES] },
      { key: 'year', label: '年代', options: [{ value: '', label: '全部' }, ...DOUBAN_YEARS] },
    ]
  }
  if (source === 'bangumi') {
    return [
      { key: 'cat', label: '类别', options: BANGUMI_CATS },
      { key: 'sort', label: '排序', mandatory: true, options: BANGUMI_SORTS },
      { key: 'year', label: '年份', options: BANGUMI_YEARS },
    ]
  }
  if (source === 'anilist') {
    return [
      { key: 'sort', label: '排序', mandatory: true, options: ANILIST_SORTS },
      { key: 'format', label: '形式', options: ANILIST_FORMATS },
      { key: 'genre', label: '风格', options: ANILIST_GENRES },
      { key: 'season', label: '季度', options: ANILIST_SEASONS },
      { key: 'season_year', label: '年份', options: ANILIST_YEARS },
      { key: 'status', label: '状态', options: ANILIST_STATUSES },
      { key: 'country', label: '地区', options: ANILIST_COUNTRIES },
    ]
  }
  return []
})

function activeBuiltinState() {
  if (selectedSource.value === 'douban') return doubanState
  if (selectedSource.value === 'bangumi') return bangumiState
  if (selectedSource.value === 'anilist') return anilistState
  return null
}

function builtinFilterValue(key) {
  const state = activeBuiltinState()
  return state ? state[key] : ''
}

function selectBuiltinFilter(group, option) {
  const state = activeBuiltinState()
  if (!state) return
  const current = String(state[group.key] ?? '')
  const value = option.value
  if (current === String(value ?? '') && !group.mandatory) {
    state[group.key] = ''
  } else {
    state[group.key] = value
  }
  void loadBrowse(true)
}

function selectMusicFilter(key, value) {
  musicState[key] = value
  if (!isSearchResult.value) {
    void loadBrowse(true)
  }
}

function updateExtraSlider(modelName, rawValue) {
  const source = selectedSource.value
  const model = extraFilterModels[source]
  if (!model) return
  const value = Number(rawValue)
  if (Number.isFinite(value)) model[modelName] = value
}

function toggleExtraSwitch(modelName, checked) {
  const source = selectedSource.value
  const model = extraFilterModels[source]
  if (!model) return
  model[modelName] = Boolean(checked)
  void loadBrowse(true)
}

function extraModelValue(modelName) {
  const source = selectedSource.value
  return extraFilterModels[source]?.[modelName]
}

function selectExtraFilter(modelName, value) {
  const source = selectedSource.value
  const model = extraFilterModels[source]
  if (!model) return
  const defaults = extraSourceDefaults[source] || {}
  if (String(model[modelName] ?? '') === String(value ?? '')) {
    model[modelName] = defaults[modelName] ?? null
  } else {
    model[modelName] = value
  }
  const depends = currentExtraSource.value?.depends || {}
  for (const [dependKey, triggerKeys] of Object.entries(depends)) {
    if (dependKey !== modelName && Array.isArray(triggerKeys) && triggerKeys.includes(modelName)) {
      model[dependKey] = defaults[dependKey] ?? null
    }
  }
  void loadBrowse(true)
}

function sourceMeta(source) {
  const key = String(source || '').toLowerCase()
  const known = SOURCE_META_FALLBACK[key] || {}
  const option = sourceOptions.value.find(item => String(item.value || '').toLowerCase() === key)
  return {
    value: key,
    label: option?.label || known.label || key || '未知来源',
    color: option?.color || known.color || '#607d8b',
    text: option?.text || known.text || '#ffffff',
  }
}

function buildSourceOptions(catalog, extras) {
  const catalogList = Array.isArray(catalog) ? catalog : []
  const builtins = []
  for (const value of BUILTIN_DISCOVER_ORDER) {
    const found = catalogList.find(item => String(item?.media_source || '').toLowerCase() === value)
    if (catalogList.length > 0 && !found) continue
    const known = SOURCE_META_FALLBACK[value] || {}
    builtins.push({
      value,
      label: found?.name || known.label || value,
      color: known.color || '#607d8b',
      text: known.text || '#ffffff',
    })
  }
  const builtinTabs = builtins.length > 0
    ? builtins
    : BUILTIN_DISCOVER_ORDER.map(value => ({
        value,
        ...SOURCE_META_FALLBACK[value],
      }))
  const seen = new Set(builtinTabs.map(item => item.value.toLowerCase()))
  const nextExtras = []
  for (const item of Array.isArray(extras) ? extras : []) {
    const value = String(item?.mediaid_prefix || item?.media_source || '').trim()
    if (!value) continue
    const key = value.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    const known = SOURCE_META_FALLBACK[key] || {}
    nextExtras.push({
      value,
      label: String(item?.name || known.label || value),
      color: known.color || '#607d8b',
      text: known.text || '#ffffff',
    })
  }
  return [...builtinTabs, ...nextExtras]
}

function badgeStyle(source) {
  const meta = sourceMeta(source)
  return { backgroundColor: meta.color, color: meta.text }
}

function normalizeDoubanImageUrl(value) {
  try {
    const parsed = new URL(value)
    const host = parsed.hostname.toLowerCase()
    if (
      host.endsWith('doubanio.com')
      && (host.startsWith('qnmob') || host.includes('-sign') || parsed.search)
      && parsed.pathname.includes('/view/photo/')
    ) {
      return `https://img3.doubanio.com${parsed.pathname}`
    }
  } catch (error) {
    // 非法 URL 时保持原值，交给后续逻辑处理
  }
  return value
}

function posterUrl(path) {
  if (!path) return ''
  let value = String(path).trim()
  if (!value) return ''
  if (value.startsWith('//')) value = `https:${value}`
  if (!/^(https?:|data:)/i.test(value) && value.toLowerCase().includes('doubanio.com')) {
    value = `https://${value}`
  }
  if (/^data:/i.test(value)) return value
  if (/^https?:\/\//i.test(value)) {
    // 豆瓣图片有防盗链，和宿主探索页一样走后端图片代理
    if (value.toLowerCase().includes('doubanio.com')) {
      value = normalizeDoubanImageUrl(value)
      return `/api/v1/system/img/0?imgurl=${encodeURIComponent(value)}`
    }
    return value.replace('/t/p/original/', '/t/p/w500/')
  }
  if (value.startsWith('/')) return `https://image.tmdb.org/t/p/w500${value}`
  return value
}

function posterSrc(key, path) {
  const url = posterUrl(path)
  if (!url) return ''
  const attempt = Number(posterRetries.value[key] || 0)
  if (attempt <= 0) return url
  const separator = url.includes('?') ? '&' : '?'
  return `${url}${separator}poster_retry=${attempt}`
}

function resetPosterState() {
  for (const timer of posterRetryTimers.values()) clearTimeout(timer)
  posterRetryTimers.clear()
  brokenPosters.value = new Set()
  posterRetries.value = {}
}

function handlePosterError(key) {
  if (!key || posterRetryTimers.has(key)) return
  const attempt = Number(posterRetries.value[key] || 0)
  if (attempt >= MAX_POSTER_RETRIES) {
    const next = new Set(brokenPosters.value)
    next.add(key)
    brokenPosters.value = next
    return
  }
  const timer = setTimeout(() => {
    posterRetryTimers.delete(key)
    posterRetries.value = {
      ...posterRetries.value,
      [key]: attempt + 1,
    }
  }, 400 * 2 ** attempt)
  posterRetryTimers.set(key, timer)
}

function markPosterBroken(key) {
  const next = new Set(brokenPosters.value)
  next.add(key)
  brokenPosters.value = next
}

function normalizeTypeLabel(value) {
  const text = String(value || '').trim()
  const lower = text.toLowerCase()
  if (lower === 'movie' || lower === 'movies' || text.includes('电影')) return '电影'
  if (['tv', 'tvs', 'series', '电视剧', '剧集', '番剧', '动画', '动漫', '纪录片', '综艺'].includes(lower) || text.includes('剧')) {
    return '电视剧'
  }
  return text
}

function genreNamesForId(genreId) {
  const target = String(genreId)
  return [...MOVIE_GENRES, ...TV_GENRES]
    .filter(item => String(item.id) === target)
    .map(item => item.label)
}

function normalizeMediaGenres(media) {
  const ids = []
  const names = []
  if (Array.isArray(media?.genre_ids)) {
    for (const value of media.genre_ids) {
      const id = Number(value)
      if (Number.isFinite(id) && !ids.includes(id)) ids.push(id)
    }
  }
  if (Array.isArray(media?.genres)) {
    for (const genre of media.genres) {
      if (genre && typeof genre === 'object') {
        const id = Number(genre.id)
        if (Number.isFinite(id) && !ids.includes(id)) ids.push(id)
        const name = String(genre.name || '').trim()
        if (name && !names.includes(name)) names.push(name)
      } else {
        const name = String(genre || '').trim()
        if (name && !names.includes(name)) names.push(name)
      }
    }
  }
  return { ids, names }
}

function groupFromMedia(media) {
  const source = String(media?.media_source || 'themoviedb').toLowerCase()
  const mediaId = media?.media_id ?? media?.tmdb_id ?? media?.douban_id ?? media?.imdb_id ?? ''
  const { ids, names } = normalizeMediaGenres(media)
  const dateText = String(media?.release_date || media?.first_air_date || '').trim()
  const yearText = media?.year ? String(media.year) : dateText.slice(0, 4)
  const isMusic = source === 'musicbrainz' || Boolean(media?.music_type)
  const musicType = isMusic ? String(media?.music_type || '').toLowerCase() : ''
  const musicTypeLabels = { album: '专辑', recording: '单曲', artist: '艺人', release_group: '专辑' }
  const typeLabel = isMusic
    ? musicTypeLabels[musicType] || (String(media?.type || '') === '音乐' ? '音乐' : normalizeTypeLabel(media?.type) || '音乐')
    : normalizeTypeLabel(media?.type)
  const payloadType = isMusic ? String(media?.type || '音乐') : (typeLabel || media?.type || null)
  const sourceInfo = {
    media_source: source,
    media_id: String(mediaId ?? ''),
    label: sourceMeta(source).label,
    title: media?.title || media?.name || '',
    original_title: media?.original_title || media?.original_name || '',
    year: yearText || null,
    type: payloadType,
    poster_path: media?.cover_url || media?.poster_path || null,
    vote_average: media?.vote_average ?? null,
    overview: media?.overview || null,
    media: {
      ...media,
      media_source: source,
      media_id: String(mediaId ?? ''),
      type: payloadType,
      title: media?.title || media?.name || '',
      year: yearText || undefined,
    },
  }
  return {
    key: `${source}:${isMusic ? `music:${musicType}` : typeLabel}:${String(mediaId ?? '') || `${sourceInfo.title}:${yearText}`}${media?.season !== undefined && media?.season !== null && media?.season !== '' ? `:s${media.season}` : ''}`,
    title: sourceInfo.title,
    original_title: sourceInfo.original_title || null,
    year: yearText || null,
    type: typeLabel || null,
    music_type: musicType || null,
    is_music: isMusic,
    poster_path: media?.cover_url || media?.poster_path || null,
    vote_average: media?.vote_average ?? null,
    overview: media?.overview || null,
    genres: names,
    genre_ids: ids,
    original_language: media?.original_language || null,
    languages: Array.isArray(media?.languages) ? media.languages : [],
    popularity: Number.isFinite(Number(media?.popularity)) ? Number(media.popularity) : null,
    vote_count: media?.vote_count !== undefined && media?.vote_count !== null ? Number(media.vote_count) : null,
    release_date: media?.release_date || null,
    first_air_date: media?.first_air_date || null,
    sources: [sourceInfo],
  }
}

class PageError extends Error {}

function extractListPayload(response) {
  if (isApiResponseFailed(response)) throw new PageError(formatError(response, '加载失败，请稍后重试'))
  if (Array.isArray(response)) return response
  if (Array.isArray(response?.data)) return response.data
  throw new PageError('来源返回的数据格式异常，请重试')
}

function sortGroups(list) {
  const sorted = [...list]
  const key = sortBy.value || 'popularity.desc'
  const [field, direction] = key.split('.')
  const sign = direction === 'asc' ? 1 : -1
  const valueOf = group => {
    if (field === 'popularity') return Number(group.popularity || 0)
    if (field === 'vote_average') return Number(group.vote_average || 0)
    if (field === 'release_date') {
      return String(group.release_date || group.first_air_date || (group.year ? `${group.year}-01-01` : ''))
    }
    if (field === 'first_air_date') {
      return String(group.first_air_date || group.release_date || (group.year ? `${group.year}-01-01` : ''))
    }
    return 0
  }
  sorted.sort((left, right) => {
    const a = valueOf(left)
    const b = valueOf(right)
    if (typeof a === 'number' && typeof b === 'number') {
      if (a !== b) return (a - b) * sign
    } else {
      const sa = String(a)
      const sb = String(b)
      if (sa !== sb) return sa < sb ? -sign : sign
    }
    return String(left.title || '').localeCompare(String(right.title || ''), 'zh-Hans-CN')
  })
  return sorted
}

// 来源分类与筛选条件：搜索模式本地筛选，浏览模式由探索接口按条件返回
const filteredResults = computed(() => {
  let list = results.value
  const selected = selectedSource.value
  // 浏览模式下列表已由所选来源的探索接口返回，不再按媒体来源二次过滤，避免扩展来源身份不一致时丢卡片
  if (!isSearchResult.value) return list
  if (selected) {
    const aliases = new Set([String(selected).toLowerCase()])
    const extra = findExtraSource(selected)
    if (extra?.media_source) aliases.add(String(extra.media_source).toLowerCase())
    if (extra?.mediaid_prefix) aliases.add(String(extra.mediaid_prefix).toLowerCase())
    list = list.filter(group =>
      (group.sources || []).some(source => aliases.has(String(source.media_source || '').toLowerCase())),
    )
  }
  if (selected === 'musicbrainz') return list

  const expectedType = filterType.value === 'tvs' ? '电视剧' : '电影'
  list = list.filter(group => {
    const type = normalizeTypeLabel(group.type)
    return !type || type === expectedType
  })
  if (filterGenre.value) {
    const genreId = Number(filterGenre.value)
    const names = genreNamesForId(genreId)
    list = list.filter(group => {
      const ids = (group.genre_ids || []).map(Number)
      if (ids.includes(genreId)) return true
      return (group.genres || []).some(name => names.includes(name))
    })
  }
  if (filterLanguage.value) {
    list = list.filter(group =>
      String(group.original_language || '').toLowerCase() === filterLanguage.value
      || (group.languages || []).map(item => String(item).toLowerCase()).includes(filterLanguage.value),
    )
  }
  const score = Number(minScore.value) || 0
  if (score > 0) {
    list = list.filter(group => Number(group.vote_average || 0) >= score)
  }
  const votes = Number(minVotes.value) || 0
  if (votes > 0) {
    list = list.filter(group => {
      if (group.vote_count === undefined || group.vote_count === null || group.vote_count === '') return true
      return Number(group.vote_count) >= votes
    })
  }
  return sortGroups(list)
})

function libraryInfo(group) {
  return libraryStatus.value[group?.key] || { inLibrary: false, server: '', subscribed: false }
}

function isInLibrary(group) {
  return Boolean(libraryInfo(group).inLibrary)
}

function isSubscribed(group) {
  return Boolean(libraryInfo(group).subscribed)
}

function isSubscribing(group) {
  return subscribingKeys.value.has(group?.key)
}

function setSubscribing(group, active) {
  if (!group?.key) return
  const next = new Set(subscribingKeys.value)
  if (active) next.add(group.key)
  else next.delete(group.key)
  subscribingKeys.value = next
}

function setGroupSubscribed(group, subscribed) {
  if (!group?.key) return
  statusOverrides.set(group.key, Boolean(subscribed))
  libraryStatus.value = {
    ...libraryStatus.value,
    [group.key]: {
      ...libraryInfo(group),
      subscribed: Boolean(subscribed),
    },
  }
}

function resetStatuses() {
  statusSeq += 1
  pendingStatuses.clear()
  failedBrowseStatuses.clear()
  activeStatuses.clear()
  loadingStatuses = false
  statusOverrides.clear()
  libraryStatus.value = {}
  unavailableSources.value = []
}

function statusQueryForGroup(group) {
  const primary = (group.sources || [])[0] || {}
  const query = {
    title: group.title || undefined,
    year: group.year ? String(group.year) : undefined,
    mtype: group.type || undefined,
  }
  if (isMusicGroup(group)) {
    query.mtype = '音乐'
    query.music_type = group.music_type || primary.media?.music_type || 'recording'
  }
  const source = primary.media_source
  const mediaId = primary.media_id
  if (source && mediaId !== undefined && mediaId !== null && String(mediaId).trim()) {
    query.media_source = source
    query.media_id = String(mediaId)
  }
  const season = primary.media?.season ?? group.season
  if (season !== undefined && season !== null && season !== '') {
    const seasonNumber = Number(season)
    if (Number.isFinite(seasonNumber)) query.season = seasonNumber
  }
  return query
}

async function loadLibraryStatuses(groups, refresh = false) {
  if (disposed) return
  for (const group of groups) {
    const key = group?.key
    if (!key || (!refresh && (pendingStatuses.has(key) || activeStatuses.has(key) || key in libraryStatus.value))) continue
    failedBrowseStatuses.delete(key)
    pendingStatuses.set(key, { group, refresh })
  }
  if (loadingStatuses || !pendingStatuses.size) return
  const runId = statusSeq
  loadingStatuses = true
  try {
    while (pendingStatuses.size && runId === statusSeq) {
      const requestedPage = browsePage.value
      const chunk = []
      for (const [key, entry] of pendingStatuses) {
        pendingStatuses.delete(key)
        activeStatuses.add(key)
        chunk.push(entry)
        if (chunk.length === 50) break
      }
      let rows = []
      try {
        const queries = chunk.map(({ group }) => statusQueryForGroup(group))
        const response = await props.api.post('media/status', queries, { feedback: 'silent' })
        rows = extractListPayload(response)
      } catch {
        // 查询失败时按缺失状态处理，片单仍可继续浏览。
      }
      if (runId !== statusSeq) return
      chunk.forEach((entry, index) => {
        const { key } = entry.group
        activeStatuses.delete(key)
        // 只跳过已有新请求的卡片，同批其他结果仍然生效。
        if (pendingStatuses.has(key)) return
        const row = rows[index]
        if (!row || typeof row !== 'object' || Array.isArray(row)) {
          if (!isSearchResult.value) {
            // 若失败回包前已经翻页，可随下一批补查。否则等到下次翻页，避免连续重试。
            const retryQueue = browsePage.value > requestedPage ? pendingStatuses : failedBrowseStatuses
            retryQueue.set(key, entry)
          }
          return
        }
        libraryStatus.value[key] = {
          inLibrary: Boolean(row.item_id),
          itemId: row.item_id || '',
          server: row.server || '',
          subscribed: statusOverrides.get(key) ?? Boolean(row.subscribed),
        }
      })
    }
  } finally {
    if (runId === statusSeq) loadingStatuses = false
  }
}

function toggleSource(source) {
  selectedSource.value = selectedSource.value === source ? '' : source
  if (!isSearchResult.value) {
    void loadBrowse(true)
  }
}

function clearSources() {
  selectedSource.value = ''
  if (!isSearchResult.value) {
    void loadBrowse(true)
  }
}

// 只展示插件定义的公开说明。宿主和第三方异常可能携带请求参数或响应正文。
const publicSourceErrors = new Set([
  '所有搜索来源均未能返回结果，请稍后重试',
  '未知的爱奇艺频道类型',
  '爱奇艺新版片库暂不可用，旧版片单无法保留当前筛选条件。请清除额外筛选，仅保留频道和排序，或稍后重试。',
  '爱奇艺新版片库和旧版片单均不可用，请稍后重试并检查网络或插件中的爱奇艺配置。',
  '获取Bangumi每日放送数据失败', '获取芒果TV探索数据失败', '获取咪咕视频探索数据失败',
  '获取CCTV探索数据失败', '获取哔哩哔哩探索数据失败', '获取腾讯视频探索数据失败',
])

function formatError(error, fallback = '请求失败，请稍后重试') {
  if (error instanceof PageError) return error.message
  const message = error?.response?.data?.message || error?.message
  return publicSourceErrors.has(message) ? message : fallback
}

function resetBrowseAndReload() {
  if (!isSearchResult.value) {
    void loadBrowse(true)
  }
}

function setFilterType(value) {
  if (filterType.value === value) return
  filterType.value = value
  if (!currentSortOptions.value.some(item => item.value === sortBy.value)) {
    sortBy.value = 'popularity.desc'
  }
  if (!currentGenreOptions.value.some(item => String(item.id) === String(filterGenre.value))) {
    filterGenre.value = ''
  }
  resetBrowseAndReload()
}

function setSortBy(value) {
  if (sortBy.value === value) return
  sortBy.value = value
  resetBrowseAndReload()
}

function selectGenre(genreId) {
  const value = String(genreId)
  filterGenre.value = filterGenre.value === value ? '' : value
  resetBrowseAndReload()
}

function selectLanguage(code) {
  filterLanguage.value = filterLanguage.value === code ? '' : code
  resetBrowseAndReload()
}

function onRatingChange() {
  resetBrowseAndReload()
}

async function ensureExtraSources() {
  if (Date.now() < extraSourcesRefreshAt) return extraSources.value
  if (!extraSourcesPromise) {
    extraSourcesPromise = props.api.get('discover/source')
      .then(response => {
        const list = extractListPayload(response)
        extraSources.value = list
        extraSourcesRefreshAt = Date.now() + (list.length ? 60000 : 15000)
        sourceOptions.value = buildSourceOptions(sourceCatalog, list)
        return list
      })
      .catch(error => {
        if (!extraSources.value.length) throw error
        extraSourcesRefreshAt = Date.now() + 15000
        return extraSources.value
      })
      .finally(() => { extraSourcesPromise = null })
  }
  return extraSourcesPromise
}

async function loadSourceOptions() {
  const [catalogResult] = await Promise.allSettled([
    props.api.get('media/source').then(extractListPayload),
    ensureExtraSources(),
  ])
  if (catalogResult.status === 'fulfilled') sourceCatalog = catalogResult.value
  sourceOptions.value = buildSourceOptions(sourceCatalog, extraSources.value)
}

function buildBuiltinBrowseRequest(source, page) {
  if (source === 'themoviedb') {
    return {
      endpoint: filterType.value === 'tvs' ? 'discover/tmdb_tvs' : 'discover/tmdb_movies',
      params: {
        sort_by: sortBy.value || 'popularity.desc',
        with_genres: filterGenre.value || '',
        with_original_language: filterLanguage.value || '',
        with_keywords: '',
        with_watch_providers: '',
        vote_average: Number(minScore.value) || 0,
        vote_count: Number(minVotes.value) || 0,
        release_date: '',
        page,
      },
    }
  }
  if (source === 'douban') {
    return {
      endpoint: `discover/douban_${doubanState.type}`,
      params: {
        sort: doubanState.sort || 'U',
        tags: [doubanState.category, doubanState.zone, doubanState.year].filter(Boolean).join(','),
        page,
      },
    }
  }
  if (source === 'bangumi') {
    return {
      endpoint: 'discover/bangumi',
      params: {
        type: 2,
        cat: bangumiState.cat !== '' ? bangumiState.cat : null,
        sort: bangumiState.sort || 'rank',
        year: bangumiState.year !== '' ? Number(bangumiState.year) : null,
        page,
      },
    }
  }
  if (source === 'anilist') {
    return {
      endpoint: 'anilist/discover',
      params: {
        sort: anilistState.sort || 'POPULARITY_DESC',
        genre: anilistState.genre || null,
        format: anilistState.format || null,
        season: anilistState.season || null,
        season_year:
          anilistState.season_year !== '' && anilistState.season_year !== null
            ? Number(anilistState.season_year)
            : null,
        status: anilistState.status || null,
        country: anilistState.country || null,
        page,
      },
    }
  }
  if (source === 'musicbrainz') {
    const params = {
      count: 30,
      media_source: 'musicbrainz',
      with_cover: musicState.cover === 'with_cover',
      mode: musicState.mode,
      page,
    }
    if (musicState.mode === 'fresh') {
      params.sort = musicState.fresh_sort
      params.days = musicState.days
      params.past = musicState.fresh_scope !== 'future'
      params.future = musicState.fresh_scope !== 'past'
    } else {
      params.entity = musicState.entity
      params.range_name = musicState.range_name
      params.sort_by = musicState.sort_by
    }
    return { endpoint: 'music/explore', params }
  }
  throw new PageError('该来源暂无默认榜单，请输入片名搜索')
}

async function loadBrowse(reset = true) {
  if (disposed || (!reset && loading.value)) return
  if (!reset && (browseLoadFailed || !browseHasMore.value)) return
  const seq = ++browseSeq
  const page = reset ? 1 : browsePage.value + 1
  if (reset) {
    browseResetInFlight = true
    searchInFlight = false
    browseLoadFailed = false
    requestSeq += 1
    resetStatuses()
    resetPosterState()
    browseKeys.clear()
    results.value = []
    total.value = 0
    browsePage.value = 1
    browseHasMore.value = false
    isSearchResult.value = false
    searched.value = false
  }
  loading.value = true
  errorMessage.value = ''
  feedback.value = ''
  try {
    const source = selectedSource.value || 'themoviedb'
    let endpoint
    let params
    if (!BUILTIN_BROWSE_SOURCES.has(source)) {
      const sources = await ensureExtraSources()
      if (seq !== browseSeq) return
      const extra = findExtraSource(source, sources)
      if (!extra?.api_path) {
        extraSourcesRefreshAt = 0
        throw new PageError('该来源暂无默认片单，请确认对应探索源已启用后重试')
      }
      if (!extraFilterModels[source]) {
        const defaults = { ...(extra.filter_params || {}) }
        extraSourceDefaults[source] = { ...defaults }
        extraFilterModels[source] = { ...defaults }
      }
      endpoint = extra.api_path
      params = { ...extraFilterModels[source], page }
    } else {
      const config = buildBuiltinBrowseRequest(source, page)
      endpoint = config.endpoint
      params = config.params
    }
    const response = await props.api.get(endpoint, { params })
    if (seq !== browseSeq) return
    const rows = extractListPayload(response)
    if (rows.length && !rows.some(row => row?.title || row?.name)) {
      throw new PageError('来源返回的片单格式异常，请重试')
    }
    const groups = rows.map(groupFromMedia).filter(group => {
      if (!group.title || browseKeys.has(group.key)) return false
      browseKeys.add(group.key)
      return true
    })
    results.value.push(...groups)
    browsePage.value = page
    total.value = results.value.length
    browseHasMore.value = groups.length > 0
    browseLoadFailed = false
    searched.value = true
    for (const [key, entry] of failedBrowseStatuses) pendingStatuses.set(key, entry)
    failedBrowseStatuses.clear()
    void loadLibraryStatuses(groups)
  } catch (error) {
    if (seq !== browseSeq) return
    if (!reset) browseLoadFailed = true
    errorMessage.value = formatError(error)
    searched.value = true
  } finally {
    if (seq === browseSeq) {
      loading.value = false
      if (reset) browseResetInFlight = false
      if (!isSearchResult.value && browseHasMore.value && !browseLoadFailed) {
        void autoLoadBrowseIfNeeded()
      }
    }
  }
}

async function runSearch() {
  const text = keyword.value.trim()
  if (!text) {
    await loadBrowse(true)
    return
  }
  if (loading.value) return
  const seq = ++requestSeq
  browseSeq += 1
  browseKeys.clear()
  browseResetInFlight = false
  browseLoadFailed = false
  resetStatuses()
  resetPosterState()
  loading.value = true
  searchInFlight = true
  errorMessage.value = ''
  feedback.value = ''
  isSearchResult.value = true
  browseHasMore.value = false
  try {
    const params = { keyword: text }
    const response = await props.api.get(`plugin/${props.pluginId}/search`, { params })
    if (seq !== requestSeq) return
    const envelope = response && typeof response === 'object' && 'success' in response
      ? response
      : { success: true, data: response }
    if (envelope.success === false) {
      errorMessage.value = formatError(envelope, '联合搜索失败')
      results.value = []
      total.value = 0
    } else {
      const data = envelope.data || {}
      if (!Array.isArray(data.items)) throw new PageError('联合搜索返回的数据格式异常，请重试')
      results.value = data.items
      unavailableSources.value = Array.isArray(data.unavailable_sources) ? data.unavailable_sources : []
      total.value = typeof data.total === 'number' ? data.total : results.value.length
    }
    searched.value = true
  } catch (error) {
    if (seq !== requestSeq) return
    errorMessage.value = formatError(error)
    results.value = []
    total.value = 0
    searched.value = true
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      searchInFlight = false
    }
  }
}

function sourceMediaDetailPayload(source, group = activeGroup.value) {
  return {
    ...(source?.media || {}),
    media_source: source?.media_source,
    media_id: source?.media_id !== undefined && source?.media_id !== null ? String(source.media_id) : '',
    title: source?.title || group?.title,
    original_title: group?.original_title || source?.original_title || undefined,
    year: source?.year || group?.year || undefined,
    type: source?.type || group?.type || undefined,
    poster_path: group?.poster_path || source?.poster_path || undefined,
    ...(isMusicGroup(group) ? { music_type: source?.media?.music_type || group?.music_type || 'recording' } : {}),
  }
}

async function openGroup(group) {
  rememberScrollPosition()
  const seq = ++detailOpenSeq
  const sources = group?.sources || []
  if (sources.length === 1 && canOpenDetail.value) {
    const source = sources[0]
    if (String(source?.media_source || '').trim() && String(source?.media_id || '').trim()) {
      activeGroup.value = null
      feedback.value = ''
      try {
        const result = await sdk.value.media.detail(sourceMediaDetailPayload(source, group))
        if (seq !== detailOpenSeq) return
        if (result && result.success === false) {
          activeGroup.value = group
          feedback.value = formatError(result, '打开详情失败')
        }
      } catch (error) {
        if (seq !== detailOpenSeq) return
        activeGroup.value = group
        feedback.value = formatError(error)
      }
      return
    }
  }
  activeGroup.value = group
  feedback.value = ''
}

function closeGroup() {
  activeGroup.value = null
  feedback.value = ''
}

function primaryMediaPayload(group) {
  const source = (group?.sources || [])[0] || {}
  const isMusic = Boolean(group?.is_music || group?.music_type || String(group?.type || '').includes('音乐'))
  return {
    ...(source.media || {}),
    media_source: source.media_source,
    media_id: source.media_id !== undefined && source.media_id !== null ? String(source.media_id) : '',
    title: source.title || group?.title,
    original_title: group?.original_title || source.original_title || undefined,
    year: source.year || group?.year || undefined,
    type: source.type || group?.type || undefined,
    poster_path: group?.poster_path || source.poster_path || undefined,
    vote_average: group?.vote_average || source.vote_average || undefined,
    overview: group?.overview || source.overview || undefined,
    ...(isMusic ? { music_type: group?.music_type || source.media?.music_type || 'recording' } : {}),
  }
}

function notifyHost(message, level = 'error') {
  const toast = sdk.value?.ui?.toast
  if (toast && typeof toast[level] === 'function') {
    toast[level](message)
  }
}

function unwrapApiData(response) {
  if (response && typeof response === 'object' && 'success' in response && 'data' in response) {
    return response.data
  }
  return response
}

function mediaTypeForSiteSearch(group) {
  const type = String(group?.type || '').trim()
  if (group?.is_music || group?.music_type || type === '音乐' || type === '专辑' || type === '单曲') {
    return 'music'
  }
  if (type === '电视剧' || type === '剧集' || type === '番剧') return 'tv'
  return 'movie'
}

async function fetchSitesForGroup(group) {
  const mediaType = mediaTypeForSiteSearch(group)
  if (siteCache.has(mediaType)) return siteCache.get(mediaType)
  if (siteRequests.has(mediaType)) return siteRequests.get(mediaType)
  const request = (async () => {
    try {
      const response = await props.api.get(`site/media/${mediaType}`)
      const data = unwrapApiData(response)
      if (!Array.isArray(data)) return []
      return data
        .filter(site => site && site.is_active !== false && site.id !== undefined && site.id !== null)
        .map(site => ({
          id: Number(site.id),
          name: String(site.name || site.domain || `站点 ${site.id}`),
        }))
        .filter(site => Number.isFinite(site.id))
    } catch {
      return []
    }
  })().then(list => {
    if (list.length > 0) siteCache.set(mediaType, list)
    return list
  }).finally(() => {
    siteRequests.delete(mediaType)
  })
  siteRequests.set(mediaType, request)
  return request
}

async function fetchSelectedSiteIds() {
  if (Array.isArray(selectedSiteIdsCache)) return selectedSiteIdsCache
  if (selectedSiteIdsPromise) return selectedSiteIdsPromise
  selectedSiteIdsPromise = (async () => {
    try {
      const response = await props.api.get('system/setting/public/IndexerSites')
      const data = unwrapApiData(response)
      const list = Array.isArray(data?.value) ? data.value : Array.isArray(data) ? data : []
      const ids = list.map(value => Number(value)).filter(value => Number.isFinite(value))
      selectedSiteIdsCache = ids
      return ids
    } catch {
      return []
    } finally {
      selectedSiteIdsPromise = null
    }
  })()
  return selectedSiteIdsPromise
}

function closeSiteDialog() {
  siteDialogOpen.value = false
  siteDialogGroup.value = null
}

function toggleSiteDialogAll() {
  if (siteDialogAllSelected.value) {
    siteDialogSelectedIds.value = []
  } else {
    siteDialogSelectedIds.value = siteDialogSites.value.map(site => site.id)
  }
}

function toggleSiteDialogSite(siteId) {
  if (siteDialogSelectedIds.value.includes(siteId)) {
    siteDialogSelectedIds.value = siteDialogSelectedIds.value.filter(id => id !== siteId)
  } else {
    siteDialogSelectedIds.value = [...siteDialogSelectedIds.value, siteId]
  }
}

async function runResourceSearch(group, sites = null) {
  rememberScrollPosition()
  try {
    const options = { media: primaryMediaPayload(group) }
    if (Array.isArray(sites)) options.sites = sites
    const result = await sdk.value.resources.search(options)
    if (result && result.success === false) {
      notifyHost(formatError(result, '打开资源搜索失败'))
    }
  } catch (error) {
    notifyHost(formatError(error))
  }
}

function confirmSiteDialogSearch() {
  const group = siteDialogGroup.value
  const selected = [...siteDialogSelectedIds.value]
  if (!group || selected.length === 0) return
  closeSiteDialog()
  void runResourceSearch(group, selected)
}

async function searchResources(group) {
  rememberScrollPosition()
  if (!canSearchResources.value) {
    notifyHost('当前宿主版本不支持资源搜索')
    return
  }
  const seq = ++siteLookupSeq
  const [sites, selectedIds] = await Promise.all([
    fetchSitesForGroup(group),
    fetchSelectedSiteIds(),
  ])
  if (seq !== siteLookupSeq) return
  if (sites.length > 0) {
    const available = new Set(sites.map(site => site.id))
    siteDialogGroup.value = group
    siteDialogSites.value = sites
    siteDialogSelectedIds.value = selectedIds.filter(id => available.has(id))
    siteDialogOpen.value = true
    return
  }
  await runResourceSearch(group)
}

function buildDirectSubscribePayload(group, media) {
  const rawType = String(media?.type || group?.type || '').trim()
  const isMusic = Boolean(group?.is_music || group?.music_type || rawType === '音乐' || rawType === '专辑' || rawType === '单曲')
  const isTv = rawType === '电视剧' || rawType === '剧集' || rawType === '番剧'
  const type = isMusic ? '音乐' : isTv ? '电视剧' : '电影'
  const musicType = isMusic ? String(group?.music_type || media?.music_type || 'recording') : ''
  const payload = {
    name: media?.title || group?.title || '',
    type,
    year: media?.year !== undefined && media?.year !== null ? String(media.year) : '',
    media_source: media?.media_source,
    media_id: media?.media_id !== undefined && media?.media_id !== null ? String(media.media_id) : '',
    season: null,
    episode_group: '',
  }
  if (musicType) {
    payload.music_type = musicType
    const totalTracks = media?.total_tracks ?? group?.total_tracks ?? group?.sources?.[0]?.media?.total_tracks
    if (musicType === 'album' && totalTracks !== undefined && totalTracks !== null && Number.isFinite(Number(totalTracks))) {
      payload.total_tracks = Number(totalTracks)
    }
  }
  return payload
}

function isTvGroup(group) {
  const type = String(group?.type || group?.sources?.[0]?.type || '').trim()
  return type === '电视剧' || type === '剧集' || type === '番剧'
}

function isMusicGroup(group) {
  const type = String(group?.type || group?.sources?.[0]?.type || '').trim()
  return Boolean(group?.is_music || group?.music_type || type === '音乐' || type === '专辑' || type === '单曲')
}

function isApiResponseFailed(response) {
  return Boolean(response && typeof response === 'object' && 'success' in response && response.success === false)
}

async function confirmUnsubscribe(group) {
  const confirm = sdk.value?.ui?.confirm
  if (typeof confirm !== 'function') return true
  try {
    return await confirm({
      title: '取消订阅',
      content: `确定取消订阅「${group?.title || ''}」吗？`,
      type: 'warn',
      confirmText: '取消订阅',
      cancelText: '保留订阅',
    })
  } catch {
    return false
  }
}

function refreshGroupStatus(group) {
  if (!group?.key) return
  statusOverrides.delete(group.key)
  delete libraryStatus.value[group.key]
  void loadLibraryStatuses([group], true)
}

async function subscribeGroup(group) {
  rememberScrollPosition()
  if (!canSubscribe.value) {
    notifyHost('当前宿主版本不支持订阅')
    return
  }
  if (!group?.key || isSubscribing(group)) return
  const media = primaryMediaPayload(group)
  // 电视剧仍沿用宿主的选季弹窗，避免丢失多季选择能力
  if (isTvGroup(group)) {
    try {
      const result = await sdk.value.subscriptions.create(media)
      if (result && result.success === false) {
        notifyHost(formatError(result, '订阅操作失败'))
      }
    } catch (error) {
      notifyHost(formatError(error))
    }
    return
  }
  if (!String(media.media_source || '').trim() || !String(media.media_id || '').trim()) {
    notifyHost('媒体身份不完整，无法订阅')
    return
  }
  setSubscribing(group, true)
  const wasSubscribed = isSubscribed(group)
  try {
    if (wasSubscribed) {
      const confirmed = await confirmUnsubscribe(group)
      if (!confirmed) return
      setGroupSubscribed(group, false)
      try {
        const response = await props.api.delete(
          `subscribe/media/${encodeURIComponent(String(media.media_id || ''))}`,
          {
            params: {
              media_source: media.media_source,
              season: null,
              ...(isMusicGroup(group) ? { music_type: group?.music_type || media?.music_type || 'recording' } : {}),
            },
            feedback: 'silent',
          },
        )
        if (isApiResponseFailed(response)) {
          setGroupSubscribed(group, true)
          notifyHost(formatError(response, '取消订阅失败'))
          return
        }
        notifyHost(`${group.title || '媒体'} 已取消订阅`, 'success')
      } catch (error) {
        setGroupSubscribed(group, true)
        notifyHost(formatError(error))
      }
      return
    }
    // 订阅时先乐观更新爱心，接口失败再回滚，避免等待接口返回后仍显示未订阅
    setGroupSubscribed(group, true)
    try {
      const response = await props.api.post('subscribe/', buildDirectSubscribePayload(group, media), {
        feedback: 'silent',
      })
      if (isApiResponseFailed(response)) {
        setGroupSubscribed(group, false)
        refreshGroupStatus(group)
        notifyHost(formatError(response, '订阅失败'))
        return
      }
      notifyHost(`${group.title || '媒体'} 订阅成功`, 'success')
    } catch (error) {
      setGroupSubscribed(group, false)
      refreshGroupStatus(group)
      notifyHost(formatError(error))
    }
  } finally {
    setSubscribing(group, false)
  }
}

async function openSourceDetail(source) {
  rememberScrollPosition()
  if (!canOpenDetail.value || !activeGroup.value) return
  feedback.value = ''
  try {
    const result = await sdk.value.media.detail(sourceMediaDetailPayload(source))
    if (result && result.success === false) {
      feedback.value = formatError(result, '打开详情失败')
      return
    }
    if (result && result.success) {
      closeGroup()
    }
  } catch (error) {
    feedback.value = formatError(error)
  }
}

function handleGlobalKeydown(event) {
  if (event.key !== 'Escape') return
  if (siteDialogOpen.value) {
    closeSiteDialog()
    return
  }
  if (activeGroup.value) closeGroup()
}

function handleWindowFocus() {
  if (Date.now() >= extraSourcesRefreshAt) void ensureExtraSources().catch(() => {})
  siteCache.clear()
  selectedSiteIdsCache = null
}

function stateStorageKey() {
  return `${STATE_STORAGE_PREFIX}:${props.pluginId || 'default'}:${props.navKey || 'search'}`
}

function clearPersistedStateOnDocumentLoad() {
  // 清理旧版遗留的会话快照。浏览器禁止存储时也可正常使用内存恢复。
  try {
    if (typeof sessionStorage === 'undefined') return
    const keys = []
    for (let index = 0; index < sessionStorage.length; index += 1) {
      const key = sessionStorage.key(index)
      if (key && key.startsWith(STATE_STORAGE_PREFIX)) keys.push(key)
    }
    keys.forEach(key => sessionStorage.removeItem(key))
  } catch (error) {
    // 存储不可用时忽略
  }
}

function applyReactiveSnapshot(target, source) {
  if (!source || typeof source !== 'object') return
  for (const key of Object.keys(target)) {
    if (source[key] !== undefined) target[key] = source[key]
  }
}

function replaceFilterModels(target, source) {
  for (const key of Object.keys(target)) delete target[key]
  if (!source || typeof source !== 'object') return
  for (const [key, value] of Object.entries(source)) {
    if (value && typeof value === 'object') {
      try {
        target[key] = JSON.parse(JSON.stringify(value))
      } catch (error) {
        target[key] = value
      }
    } else {
      target[key] = value
    }
  }
}

function resolveScrollContainer() {
  if (scrollContainerEl !== undefined) return scrollContainerEl
  scrollContainerEl = null
  if (typeof window === 'undefined') return null
  let el = pageRef.value?.parentElement
  while (el && el !== document.body && el !== document.documentElement) {
    const overflowY = window.getComputedStyle(el).overflowY
    if (overflowY === 'auto' || overflowY === 'scroll' || overflowY === 'overlay') {
      scrollContainerEl = el
      break
    }
    el = el.parentElement
  }
  return scrollContainerEl
}

function rememberScrollPosition() {
  if (typeof window === 'undefined') return
  const container = resolveScrollContainer()
  scrollSnapshot.windowY = Math.max(
    0,
    Number(window.scrollY || document.documentElement?.scrollTop || document.body?.scrollTop || 0),
  )
  scrollSnapshot.containerTop = container ? container.scrollTop : null
}

function handlePageScroll() {
  rememberScrollPosition()
}

function restoreScrollPosition(scroll) {
  if (!scroll || typeof window === 'undefined') return
  const targetY = Math.max(0, Number(scroll.windowY) || 0)
  const targetContainerTop = scroll.containerTop === null || scroll.containerTop === undefined
    ? null
    : Math.max(0, Number(scroll.containerTop) || 0)
  if (targetY <= 0 && (!targetContainerTop || targetContainerTop <= 0)) return
  let frames = 0
  const apply = () => {
    const container = resolveScrollContainer()
    if (container && targetContainerTop !== null) container.scrollTop = targetContainerTop
    if (targetY > 0) window.scrollTo(0, targetY)
    rememberScrollPosition()
  }
  const reapplyIfLost = () => {
    const liveY = Math.max(0, Number(window.scrollY || 0))
    const liveContainerTop = resolveScrollContainer()?.scrollTop ?? 0
    const windowLost = targetY > 0 && liveY < targetY - 2
    const containerLost = Boolean(targetContainerTop && liveContainerTop < targetContainerTop - 2)
    if (windowLost || containerLost) apply()
  }
  apply()
  const step = () => {
    if (frames >= 2) return
    frames += 1
    requestAnimationFrame(() => {
      reapplyIfLost()
      step()
    })
  }
  step()
  if (applyScrollTimer) clearTimeout(applyScrollTimer)
  applyScrollTimer = setTimeout(() => {
    applyScrollTimer = null
    reapplyIfLost()
  }, 120)
}

function buildStatePayload() {
  const unstable = loading.value && (browseResetInFlight || searchInFlight)
  const pendingSearch = searchInFlight && Boolean(String(keyword.value || '').trim())
  return {
    unavailableSources: unavailableSources.value,
    errorMessage: unstable ? '' : errorMessage.value,
    browseLoadFailed: !unstable && browseLoadFailed,
    keyword: keyword.value,
    selectedSource: selectedSource.value,
    sourceOptions: sourceOptions.value,
    filterType: filterType.value,
    sortBy: sortBy.value,
    filterGenre: filterGenre.value,
    filterLanguage: filterLanguage.value,
    minScore: minScore.value,
    minVotes: minVotes.value,
    doubanState: { ...doubanState },
    bangumiState: { ...bangumiState },
    anilistState: { ...anilistState },
    musicState: { ...musicState },
    extraFilterModels: JSON.parse(JSON.stringify(extraFilterModels)),
    extraSourceDefaults: JSON.parse(JSON.stringify(extraSourceDefaults)),
    results: unstable ? [] : results.value,
    total: unstable ? 0 : total.value,
    browsePage: unstable ? 1 : browsePage.value,
    browseHasMore: unstable ? false : browseHasMore.value,
    isSearchResult: unstable ? pendingSearch : isSearchResult.value,
    searched: unstable ? false : searched.value,
    scroll: { ...scrollSnapshot },
  }
}

function persistState() {
  const key = stateStorageKey()
  pageStates.delete(key)
  pageStates.set(key, buildStatePayload())
  // 宿主允许多个插件分身，限制离开页面后仍驻留的独立列表数量。
  if (pageStates.size > 3) pageStates.delete(pageStates.keys().next().value)
}

function restoreState() {
  const key = stateStorageKey()
  const data = pageStates.get(key)
  if (!data) return null
  pageStates.delete(key)
  unavailableSources.value = data.unavailableSources
  errorMessage.value = data.errorMessage
  browseLoadFailed = data.browseLoadFailed
  keyword.value = typeof data.keyword === 'string' ? data.keyword : ''
  selectedSource.value = typeof data.selectedSource === 'string' ? data.selectedSource : 'themoviedb'
  if (Array.isArray(data.sourceOptions) && data.sourceOptions.length > 0) {
    sourceOptions.value = data.sourceOptions
  }
  filterType.value = data.filterType === 'tvs' ? 'tvs' : 'movies'
  sortBy.value = typeof data.sortBy === 'string' && data.sortBy ? data.sortBy : 'popularity.desc'
  filterGenre.value = data.filterGenre === undefined || data.filterGenre === null
    ? ''
    : String(data.filterGenre)
  filterLanguage.value = typeof data.filterLanguage === 'string' ? data.filterLanguage : ''
  minScore.value = Number.isFinite(Number(data.minScore)) ? Number(data.minScore) : 0
  minVotes.value = Number.isFinite(Number(data.minVotes)) ? Number(data.minVotes) : 10
  applyReactiveSnapshot(doubanState, data.doubanState)
  applyReactiveSnapshot(bangumiState, data.bangumiState)
  applyReactiveSnapshot(anilistState, data.anilistState)
  applyReactiveSnapshot(musicState, data.musicState)
  replaceFilterModels(extraFilterModels, data.extraFilterModels)
  replaceFilterModels(extraSourceDefaults, data.extraSourceDefaults)
  results.value = Array.isArray(data.results) ? data.results : []
  total.value = Number.isFinite(Number(data.total)) ? Number(data.total) : results.value.length
  browsePage.value = Number.isFinite(Number(data.browsePage)) && Number(data.browsePage) >= 1
    ? Math.floor(Number(data.browsePage))
    : 1
  browseHasMore.value = Boolean(data.browseHasMore)
  isSearchResult.value = Boolean(data.isSearchResult)
  searched.value = Boolean(data.searched)
  const scroll = data.scroll && typeof data.scroll === 'object' ? data.scroll : null
  scrollSnapshot.windowY = Math.max(0, Number(scroll?.windowY) || 0)
  scrollSnapshot.containerTop = scroll?.containerTop === null || scroll?.containerTop === undefined
    ? null
    : Math.max(0, Number(scroll.containerTop) || 0)
  return { hasResults: searched.value, scroll }
}

function retryBrowseLoad() {
  browseLoadFailed = false
  void loadBrowse(false)
}

function retryBrowseError() {
  if (results.value.length > 0) retryBrowseLoad()
  else resetBrowseAndReload()
}

async function autoLoadBrowseIfNeeded() {
  if (typeof window === 'undefined') return
  if (isSearchResult.value || !browseHasMore.value || loading.value || browseLoadFailed || !searched.value) return
  await nextTick()
  if (isSearchResult.value || !browseHasMore.value || loading.value || browseLoadFailed || !searched.value) return
  const sentinel = loadMoreSentinel.value
  if (!sentinel) return
  const rect = sentinel.getBoundingClientRect()
  const viewportHeight = window.innerHeight || document.documentElement?.clientHeight || 0
  if (rect.top <= viewportHeight + AUTO_LOAD_MARGIN) {
    await loadBrowse(false)
  }
}

function setupLoadMoreObserver() {
  if (typeof IntersectionObserver === 'undefined') return
  if (loadMoreObserver) loadMoreObserver.disconnect()
  loadMoreObserver = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) {
      void autoLoadBrowseIfNeeded()
    }
  }, { root: null, rootMargin: `${AUTO_LOAD_MARGIN}px 0px`, threshold: 0 })
  if (loadMoreSentinel.value) loadMoreObserver.observe(loadMoreSentinel.value)
}

// 搜索只查询当前筛选结果。切换来源时复用已完成和正在查询的状态。
watch(filteredResults, groups => {
  if (!isSearchResult.value || searchInFlight) return
  for (const [key, entry] of pendingStatuses) {
    if (!entry.refresh) pendingStatuses.delete(key)
  }
  void loadLibraryStatuses(groups)
})
watch(loadMoreSentinel, (el, prev) => {
  if (!loadMoreObserver) return
  if (prev) loadMoreObserver.unobserve(prev)
  if (el) {
    loadMoreObserver.observe(el)
    void autoLoadBrowseIfNeeded()
  }
})

onMounted(() => {
  window.addEventListener('keydown', handleGlobalKeydown)
  window.addEventListener('focus', handleWindowFocus)
  window.addEventListener('scroll', handlePageScroll, { passive: true, capture: true })
  window.addEventListener('pagehide', persistState)
  resolveScrollContainer()
  setupLoadMoreObserver()
  if (isFirstMountInDocument) {
    clearPersistedStateOnDocumentLoad()
  }
  const restored = restoreState()
  void loadSourceOptions()
  if (restored) {
    if (restored.hasResults) {
      if (!isSearchResult.value) {
        for (const group of results.value) browseKeys.add(group.key)
        void loadLibraryStatuses(results.value)
      }
      void nextTick(() => {
        restoreScrollPosition(restored.scroll)
        if (!isSearchResult.value) void autoLoadBrowseIfNeeded()
      })
    } else if (isSearchResult.value && String(keyword.value || '').trim()) {
      void runSearch()
    } else {
      void loadBrowse(true)
    }
  } else {
    void loadBrowse(true)
  }
})

onBeforeUnmount(() => {
  persistState()
  disposed = true
  requestSeq += 1
  browseSeq += 1
  detailOpenSeq += 1
  siteLookupSeq += 1
  resetStatuses()
  window.removeEventListener('keydown', handleGlobalKeydown)
  window.removeEventListener('focus', handleWindowFocus)
  window.removeEventListener('scroll', handlePageScroll, true)
  window.removeEventListener('pagehide', persistState)
  if (applyScrollTimer) {
    clearTimeout(applyScrollTimer)
    applyScrollTimer = null
  }
  if (loadMoreObserver) {
    loadMoreObserver.disconnect()
    loadMoreObserver = null
  }
  resetPosterState()
})
</script>

<template>
  <div ref="pageRef" class="es-page">
    <header class="es-header">
      <div class="es-heading">
        <div class="es-heading-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor">
            <path :d="MOVIE_PATH" />
          </svg>
        </div>
        <div>
          <h1 class="es-title">联合搜索</h1>
          <p class="es-subtitle">同一作品只显示一张卡片，并标出拥有它的来源平台</p>
        </div>
        <a
          class="es-doc-link"
          :href="TUTORIAL_URL"
          target="_blank"
          rel="noopener noreferrer"
        >
          📖 使用教程
        </a>
      </div>

      <form class="es-search-form" @submit.prevent="runSearch">
        <input
          v-model="keyword"
          class="es-search-input"
          type="search"
          placeholder="输入片名搜索，留空显示热门影视"
          autocomplete="off"
        />
        <button class="es-search-btn" type="submit" :disabled="loading">
          {{ loading ? (isSearchResult ? '搜索中…' : '加载中…') : '搜索' }}
        </button>
      </form>

      <div class="es-source-filter" aria-label="来源筛选">
        <span class="es-filter-label">来源</span>
        <button
          type="button"
          class="es-filter-chip"
          :class="{ active: selectedSource === '' }"
          @click="clearSources"
        >
          全部来源
        </button>
        <button
          v-for="item in sourceOptions"
          :key="item.value"
          type="button"
          class="es-filter-chip"
          :class="{ active: selectedSource === item.value }"
          @click="toggleSource(item.value)"
        >
          {{ item.label }}
        </button>
      </div>

      <div v-if="showTmdbFilters" class="es-filter-rows">
        <div class="es-filter-row">
          <span class="es-filter-label">类型</span>
          <div class="es-filter-chips">
            <button
              type="button"
              class="es-filter-chip"
              :class="{ active: filterType === 'movies' }"
              @click="setFilterType('movies')"
            >
              电影
            </button>
            <button
              type="button"
              class="es-filter-chip"
              :class="{ active: filterType === 'tvs' }"
              @click="setFilterType('tvs')"
            >
              电视剧
            </button>
          </div>
        </div>

        <div class="es-filter-row">
          <span class="es-filter-label">排序</span>
          <div class="es-filter-chips">
            <button
              v-for="item in currentSortOptions"
              :key="item.value"
              type="button"
              class="es-filter-chip"
              :class="{ active: sortBy === item.value }"
              @click="setSortBy(item.value)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="es-filter-row">
          <span class="es-filter-label">风格</span>
          <div class="es-filter-chips">
            <button
              v-for="item in currentGenreOptions"
              :key="item.id"
              type="button"
              class="es-filter-chip"
              :class="{ active: String(filterGenre) === String(item.id) }"
              @click="selectGenre(item.id)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="es-filter-row">
          <span class="es-filter-label">语言</span>
          <div class="es-filter-chips">
            <button
              v-for="item in LANGUAGE_OPTIONS"
              :key="item.code"
              type="button"
              class="es-filter-chip"
              :class="{ active: filterLanguage === item.code }"
              @click="selectLanguage(item.code)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="es-filter-row">
          <span class="es-filter-label">评分</span>
          <div class="es-rating-filter">
            <span class="es-filter-chip es-rating-readout" :class="{ active: Number(minScore) > 0 }">
              ★ {{ Number(minScore) > 0 ? `≥ ${minScore}` : '全部' }}
            </span>
            <input
              v-model.number="minScore"
              class="es-rating-slider"
              type="range"
              min="0"
              max="10"
              step="1"
              aria-label="最低评分"
              @change="onRatingChange"
            />
            <label class="es-vote-count">
              <span>人数 ≥</span>
              <input
                v-model.number="minVotes"
                type="number"
                min="0"
                step="1"
                aria-label="最少评分人数"
                @change="onRatingChange"
              />
            </label>
          </div>
        </div>
      </div>

      <div v-else-if="selectedSource === 'musicbrainz' && !isSearchResult" class="es-filter-rows">
        <div
          v-for="group in musicFilterGroups"
          :key="group.key"
          class="es-filter-row"
        >
          <span class="es-filter-label">{{ group.label }}</span>
          <div class="es-filter-chips">
            <button
              v-for="option in group.options"
              :key="String(option.value)"
              type="button"
              class="es-filter-chip"
              :class="{ active: String(musicState[group.key] ?? '') === String(option.value ?? '') }"
              @click="selectMusicFilter(group.key, option.value)"
            >
              {{ option.label }}
            </button>
          </div>
        </div>
      </div>

      <div v-else-if="isExtraSelected && currentExtraFilterRows.length" class="es-filter-rows">
        <template
          v-for="row in currentExtraFilterRows"
          :key="`${row.type}:${row.model || ''}:${row.label}:${row.switch?.model || ''}:${row.slider?.model || ''}`"
        >
          <div v-if="row.type === 'control'" class="es-filter-row">
            <span class="es-filter-label">{{ row.label }}</span>
            <div class="es-rating-filter">
              <label
                v-if="row.switch"
                class="es-filter-chip es-inline-check"
                :class="{ active: Boolean(extraModelValue(row.switch.model)) }"
              >
                <input
                  type="checkbox"
                  :checked="Boolean(extraModelValue(row.switch.model))"
                  @change="toggleExtraSwitch(row.switch.model, $event.target.checked)"
                />
                {{ row.switch.label }}
              </label>
              <input
                v-if="row.slider"
                class="es-rating-slider"
                type="range"
                :min="row.slider.min"
                :max="row.slider.max"
                :step="row.slider.step"
                :value="Number(extraModelValue(row.slider.model) ?? row.slider.min)"
                @input="updateExtraSlider(row.slider.model, $event.target.value)"
                @change="loadBrowse(true)"
              />
            </div>
          </div>
          <div v-else class="es-filter-row">
            <span class="es-filter-label">{{ row.label }}</span>
            <div class="es-filter-chips">
              <button
                v-for="chip in row.chips"
                :key="String(chip.value)"
                type="button"
                class="es-filter-chip"
                :class="{ active: String(extraModelValue(row.model) ?? '') === String(chip.value ?? '') }"
                @click="selectExtraFilter(row.model, chip.value)"
              >
                {{ chip.text }}
              </button>
            </div>
          </div>
        </template>
      </div>

      <div v-else-if="builtinSourceFilterGroups.length" class="es-filter-rows">
        <div
          v-for="group in builtinSourceFilterGroups"
          :key="group.key"
          class="es-filter-row"
        >
          <span class="es-filter-label">{{ group.label }}</span>
          <div class="es-filter-chips">
            <button
              v-for="option in group.options"
              :key="String(option.value)"
              type="button"
              class="es-filter-chip"
              :class="{ active: String(builtinFilterValue(group.key) ?? '') === String(option.value ?? '') }"
              @click="selectBuiltinFilter(group, option)"
            >
              {{ option.label }}
            </button>
          </div>
        </div>
      </div>
    </header>

    <div v-if="errorMessage && results.length === 0 && !loading" class="es-state es-state-error">
      <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
        <path :d="ALERT_CIRCLE_PATH" />
      </svg>
      <span>{{ errorMessage }}</span>
      <button
        v-if="!isSearchResult"
        type="button"
        class="es-error-retry"
        @click="retryBrowseError"
      >
        重试
      </button>
    </div>

    <div v-else-if="loading && results.length === 0" class="es-state">
      <span class="es-spinner" aria-hidden="true"></span>
      <span>{{ isSearchResult ? '正在联合搜索多个来源…' : '正在加载热门影视…' }}</span>
    </div>

    <div v-else-if="searched && filteredResults.length === 0" class="es-state">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true">
        <path :d="MOVIE_PATH" />
      </svg>
      <span>{{ results.length > 0 && selectedSource && isSearchResult ? '已选来源下没有相关作品' : '没有找到相关作品' }}</span>
      <span v-if="unavailableSources.length">{{ unavailableSources.join('、') }} 暂未返回结果</span>
    </div>

    <div v-else-if="!searched && !loading" class="es-state es-state-tip">
      <svg viewBox="0 0 24 24" width="21" height="21" fill="currentColor" aria-hidden="true">
        <path :d="MAGNIFY_PATH" />
      </svg>
      <span>输入关键词开始搜索，结果会按作品自动合并</span>
    </div>

    <template v-else>
      <div class="es-result-meta">
        共 {{ filteredResults.length }} 部作品
        <span v-if="isSearchResult && selectedSource && filteredResults.length !== total">（全部 {{ total }} 部）</span>
        <span v-else-if="!isSearchResult" class="es-browse-tag">{{ browseTag }}</span>
        <span v-if="unavailableSources.length" :title="unavailableSources.join('、')">{{ unavailableSources.length }} 个来源暂未返回结果</span>
        <span v-if="loading && results.length > 0" class="es-inline-loading">更新中…</span>
      </div>
      <div class="es-grid">
        <article
          v-for="group in filteredResults"
          :key="group.key"
          class="es-card"
          tabindex="0"
          @click="openGroup(group)"
          @keydown.enter.prevent="openGroup(group)"
        >
          <div class="es-poster">
            <img
              v-if="group.poster_path && !brokenPosters.has(group.key)"
              :src="posterSrc(group.key, group.poster_path)"
              :alt="group.title"
              loading="lazy"
              referrerpolicy="no-referrer"
              @error="handlePosterError(group.key)"
            />
            <div v-else class="es-poster-empty">
              <svg viewBox="0 0 24 24" width="38" height="38" fill="currentColor" aria-hidden="true">
                <path :d="MOVIE_PATH" />
              </svg>
            </div>
            <span class="es-type-badge">{{ group.type || '影视' }}</span>
            <span
              v-if="isInLibrary(group)"
              class="es-library-badge"
              :title="`本地影视库已有${libraryInfo(group).server ? `（${libraryInfo(group).server}）` : ''}`"
              aria-label="本地影视库已有"
            >
              <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                <path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z" />
              </svg>
            </span>
            <span
              v-if="group.vote_average"
              class="es-rating-badge"
              :class="{ 'has-library': isInLibrary(group) }"
            >★ {{ Number(group.vote_average).toFixed(1) }}</span>
            <span
              class="es-subscribe-badge"
              :class="{ subscribed: isSubscribed(group) }"
              :title="isSubscribed(group) ? '已订阅' : '未订阅'"
              :aria-label="isSubscribed(group) ? '已订阅' : '未订阅'"
            >
              <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
                <path :d="isSubscribed(group) ? HEART_FILLED_PATH : HEART_OUTLINE_PATH" />
              </svg>
            </span>
            <div
              v-if="canSearchResources || canSubscribe"
              class="es-hover-actions"
              @click.stop
            >
              <button
                v-if="canSearchResources"
                type="button"
                class="es-action-btn"
                title="搜索资源"
                aria-label="搜索资源"
                @click.stop="searchResources(group)"
              >
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  <path :d="MAGNIFY_PATH" />
                </svg>
              </button>
              <span class="es-action-spacer"></span>
              <button
                v-if="canSubscribe"
                type="button"
                class="es-action-btn"
                :class="{ subscribed: isSubscribed(group), pending: isSubscribing(group) }"
                :disabled="isSubscribing(group)"
                :title="isSubscribing(group) ? '处理中…' : isSubscribed(group) ? '已订阅' : '订阅'"
                :aria-label="isSubscribing(group) ? '处理中' : isSubscribed(group) ? '已订阅' : '订阅'"
                @click.stop="subscribeGroup(group)"
              >
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  <path :d="isSubscribed(group) ? HEART_FILLED_PATH : HEART_OUTLINE_PATH" />
                </svg>
              </button>
            </div>
          </div>
          <div class="es-card-body">
            <div class="es-badges">
              <span
                v-for="source in group.sources"
                :key="`${source.media_source}:${source.media_id}`"
                class="es-source-badge"
                :style="badgeStyle(source.media_source)"
              >
                {{ source.label || sourceMeta(source.media_source).label }}
              </span>
            </div>
            <h2 class="es-card-title" :title="group.title">{{ group.title || '未知标题' }}</h2>
            <p class="es-card-sub">
              {{ group.year || '年份未知' }}
              <span v-if="group.sources.length > 1"> · {{ group.sources.length }} 个来源</span>
            </p>
          </div>
        </article>
      </div>
      <div v-if="errorMessage" class="es-inline-error" role="status">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
          <path :d="ALERT_CIRCLE_PATH" />
        </svg>
        <span>{{ errorMessage }}</span>
        <button v-if="!isSearchResult" type="button" class="es-error-retry" @click="retryBrowseError">
          重试
        </button>
      </div>
      <div
        v-if="!isSearchResult"
        ref="loadMoreSentinel"
        class="es-load-more-sentinel"
        aria-hidden="true"
      ></div>
    </template>

    <div v-if="activeGroup" class="es-modal" @click.self="closeGroup">
      <div class="es-modal-panel" role="dialog" aria-modal="true">
        <button type="button" class="es-modal-close" aria-label="关闭" @click="closeGroup">×</button>
        <div class="es-modal-head">
          <div class="es-modal-poster">
            <img
              v-if="activeGroup.poster_path && !brokenPosters.has(`modal:${activeGroup.key}`)"
              :src="posterSrc(`modal:${activeGroup.key}`, activeGroup.poster_path)"
              :alt="activeGroup.title"
              referrerpolicy="no-referrer"
              @error="handlePosterError(`modal:${activeGroup.key}`)"
            />
            <div v-else class="es-poster-empty">
              <svg viewBox="0 0 24 24" width="38" height="38" fill="currentColor" aria-hidden="true">
                <path :d="MOVIE_PATH" />
              </svg>
            </div>
          </div>
          <div class="es-modal-info">
            <h2>{{ activeGroup.title }}</h2>
            <p v-if="activeGroup.original_title && activeGroup.original_title !== activeGroup.title" class="es-modal-original">
              {{ activeGroup.original_title }}
            </p>
            <p class="es-modal-meta">
              {{ activeGroup.type || '影视' }}
              <span> · {{ activeGroup.year || '年份未知' }}</span>
              <span v-if="activeGroup.vote_average"> · ★ {{ Number(activeGroup.vote_average).toFixed(1) }}</span>
              <span v-if="isInLibrary(activeGroup)" class="es-modal-library">
                ✓ 本地影视库已有<template v-if="libraryInfo(activeGroup).server">（{{ libraryInfo(activeGroup).server }}）</template>
              </span>
              <span v-if="isSubscribed(activeGroup)" class="es-modal-subscribed">♥ 已订阅</span>
            </p>
            <p v-if="activeGroup.overview" class="es-modal-overview">{{ activeGroup.overview }}</p>
          </div>
        </div>

        <h3 class="es-modal-section-title">可用来源（{{ activeGroup.sources.length }}）</h3>
        <ul class="es-source-list">
          <li v-for="source in activeGroup.sources" :key="`${source.media_source}:${source.media_id}`" class="es-source-row">
            <span class="es-source-badge" :style="badgeStyle(source.media_source)">
              {{ source.label || sourceMeta(source.media_source).label }}
            </span>
            <div class="es-source-detail">
              <strong>{{ source.title || activeGroup.title }}</strong>
              <span>
                {{ source.year || activeGroup.year || '年份未知' }}
                <template v-if="source.vote_average"> · ★ {{ Number(source.vote_average).toFixed(1) }}</template>
              </span>
            </div>
            <button
              v-if="canOpenDetail"
              type="button"
              class="es-detail-btn"
              @click="openSourceDetail(source)"
            >
              查看详情
            </button>
          </li>
        </ul>
        <p v-if="feedback" class="es-feedback">{{ feedback }}</p>
        <p v-if="!canOpenDetail" class="es-modal-hint">当前宿主版本未提供详情跳转能力，仅展示来源信息。</p>
      </div>
    </div>

    <div v-if="siteDialogOpen" class="es-site-dialog" @click.self="closeSiteDialog">
      <div class="es-site-panel" role="dialog" aria-modal="true" aria-label="选择站点">
        <div class="es-site-head">
          <div class="es-site-title">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
              <path d="M17.9,17.39C17.64,16.59 16.89,16 16,16H15V13A1,1 0 0,0 14,12H8V10H10A1,1 0 0,0 11,9V7H13A2,2 0 0,0 15,5V4.59C17.93,5.77 20,8.64 20,12C20,14.08 19.2,15.97 17.9,17.39M11,19.93C7.05,19.44 4,16.08 4,12C4,11.38 4.08,10.78 4.21,10.21L9,15V16A2,2 0 0,0 11,18M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z" />
            </svg>
            <h2>选择站点</h2>
          </div>
          <button type="button" class="es-site-close" aria-label="关闭" @click="closeSiteDialog">×</button>
        </div>
        <div class="es-site-body">
          <div class="es-site-toolbar">
            <button
              type="button"
              class="es-site-all-btn"
              :class="{ clear: siteDialogAllSelected }"
              @click="toggleSiteDialogAll"
            >
              <svg v-if="!siteDialogAllSelected" viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
                <path d="M18.6 5.4 21 7.8 9.8 19 5.4 14.6l2.4-2.4 2 2L18.6 5.4zM2.8 9.4 5.2 7l1.6 1.6-2.4 2.4-1.6-1.6z" />
              </svg>
              <svg v-else viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
                <path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm5 6.4L8.4 17 5 13.6l1.4-1.4 2 2 7.2-7.2L17 8.4z" />
              </svg>
              <span>{{ siteDialogAllSelected ? '取消全选' : '选择全部' }}</span>
            </button>
            <span class="es-site-count" :class="{ active: siteDialogSelectedIds.length > 0 }">
              已选择 {{ siteDialogSelectedIds.length }}/{{ siteDialogSites.length }} 个站点
            </span>
          </div>
          <div class="es-site-grid">
            <button
              v-for="site in siteDialogSites"
              :key="site.id"
              type="button"
              class="es-site-item"
              :class="{ selected: siteDialogSelectedIds.includes(site.id) }"
              @click="toggleSiteDialogSite(site.id)"
            >
              <span class="es-site-check" aria-hidden="true">
                <svg v-if="siteDialogSelectedIds.includes(site.id)" viewBox="0 0 24 24" width="18" height="18">
                  <circle cx="12" cy="12" r="9" fill="currentColor" />
                  <path d="M8 12.2l2.6 2.6 5.4-5.4" fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="18" height="18">
                  <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2" />
                </svg>
              </span>
              <span class="es-site-name">{{ site.name }}</span>
            </button>
          </div>
        </div>
        <div class="es-site-foot">
          <button
            type="button"
            class="es-site-search-btn"
            :disabled="siteDialogSelectedIds.length === 0"
            @click="confirmSiteDialogSearch"
          >
            <svg viewBox="0 0 24 24" width="17" height="17" fill="currentColor" aria-hidden="true">
              <path :d="MAGNIFY_PATH" />
            </svg>
            <span>搜索</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.es-page {
  padding: 16px 20px 96px;
  color: rgb(var(--v-theme-on-surface, 255, 255, 255));
}

.es-header {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-bottom: 18px;
}

.es-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
}

.es-doc-link {
  display: inline-flex;
  align-items: center;
  margin-left: auto;
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid rgba(22, 177, 255, 0.5);
  background: rgba(22, 177, 255, 0.12);
  color: #4fc3f7;
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  transition: background 0.2s, border-color 0.2s;
}

.es-doc-link:hover {
  background: rgba(22, 177, 255, 0.22);
  border-color: rgba(22, 177, 255, 0.8);
}

.es-heading-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  background: linear-gradient(135deg, rgba(22, 177, 255, 0.28), rgba(124, 77, 255, 0.32));
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.12);
  font-size: 26px;
  color: #4fc3f7;
}

.es-title {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.5px;
}

.es-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  opacity: 0.72;
}

.es-search-form {
  display: flex;
  gap: 10px;
  width: 100%;
  max-width: 720px;
}

.es-search-input {
  flex: 1;
  min-width: 0;
  height: 44px;
  padding: 0 16px;
  border-radius: 12px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.16);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.06);
  color: inherit;
  font-size: 15px;
  outline: none;
  transition: border-color 0.2s, background 0.2s;
}

.es-search-input:focus {
  border-color: rgba(22, 177, 255, 0.8);
  background: rgba(22, 177, 255, 0.08);
}

.es-search-input::placeholder {
  color: currentColor;
  opacity: 0.5;
}

.es-search-btn {
  height: 44px;
  padding: 0 24px;
  border: none;
  border-radius: 12px;
  background: linear-gradient(135deg, #16b1ff, #6c7bff);
  color: #fff;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.2s, transform 0.15s;
}

.es-search-btn:hover:not(:disabled) {
  transform: translateY(-1px);
}

.es-search-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.es-source-filter {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.es-filter-chip {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.16);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.04);
  color: inherit;
  font-size: 12px;
  cursor: pointer;
  opacity: 0.78;
  transition: all 0.2s;
}

.es-filter-chip:hover {
  opacity: 1;
  border-color: rgba(22, 177, 255, 0.5);
}

.es-filter-chip.active {
  background: rgba(22, 177, 255, 0.2);
  border-color: rgba(22, 177, 255, 0.8);
  color: #4fc3f7;
  opacity: 1;
}

.es-filter-label {
  flex: 0 0 auto;
  min-width: 38px;
  padding-top: 5px;
  font-size: 12.5px;
  font-weight: 600;
  opacity: 0.72;
}

.es-source-filter {
  align-items: center;
}

.es-source-filter .es-filter-label {
  padding-top: 0;
}

.es-filter-rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.es-filter-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.es-filter-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.es-rating-filter {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.es-rating-readout {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: default;
}

.es-rating-slider {
  width: 170px;
  accent-color: #7c4dff;
  cursor: pointer;
}

.es-vote-count {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  opacity: 0.86;
}

.es-vote-count input {
  width: 56px;
  padding: 4px 6px;
  border-radius: 8px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.18);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.06);
  color: inherit;
  font-size: 12px;
  outline: none;
}

.es-inline-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.es-inline-check input {
  margin: 0;
  accent-color: #7c4dff;
}

.es-browse-tag {
  margin-left: 8px;
  opacity: 0.8;
}

.es-inline-loading {
  margin-left: 8px;
  color: #4fc3f7;
}

.es-load-more-sentinel {
  width: 100%;
  height: 1px;
}

.es-error-retry {
  padding: 4px 12px;
  border-radius: 8px;
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.es-inline-error {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
  padding: 10px 14px;
  border-radius: 10px;
  border: 1px solid rgba(255, 107, 107, 0.35);
  background: rgba(255, 107, 107, 0.08);
  color: #ff6b6b;
  font-size: 13px;
}

.es-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 64px 16px;
  font-size: 15px;
  opacity: 0.78;
}

.es-state-error {
  color: #ff6b6b;
  opacity: 1;
}

.es-state-tip {
  opacity: 0.62;
}

.es-spinner {
  width: 20px;
  height: 20px;
  border: 2px solid rgba(255, 255, 255, 0.2);
  border-top-color: #16b1ff;
  border-radius: 50%;
  animation: es-spin 0.8s linear infinite;
}

@keyframes es-spin {
  to {
    transform: rotate(360deg);
  }
}

.es-result-meta {
  margin-bottom: 10px;
  font-size: 13px;
  opacity: 0.66;
}

.es-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 18px 16px;
}

@media (max-width: 600px) {
  .es-page {
    padding: 12px 12px 96px;
  }

  .es-grid {
    grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
    gap: 14px 10px;
  }
}

.es-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.05);
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
  cursor: pointer;
  outline: none;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}

.es-card:hover,
.es-card:focus-visible {
  transform: translateY(-3px);
  border-color: rgba(22, 177, 255, 0.55);
  box-shadow: 0 12px 26px rgba(0, 0, 0, 0.35);
}

.es-poster {
  position: relative;
  aspect-ratio: 2 / 3;
  background: linear-gradient(145deg, rgba(var(--v-theme-on-surface, 255, 255, 255), 0.08), rgba(0, 0, 0, 0.32));
  overflow: hidden;
}

.es-poster img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.es-poster-empty {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 34px;
  opacity: 0.35;
}

.es-type-badge,
.es-rating-badge {
  position: absolute;
  top: 8px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: rgba(0, 0, 0, 0.62);
  color: #fff;
  backdrop-filter: blur(4px);
}

.es-type-badge {
  left: 8px;
}

.es-rating-badge {
  right: 8px;
  color: #ffd54f;
}

.es-rating-badge.has-library {
  right: 38px;
}

.es-library-badge {
  position: absolute;
  top: 8px;
  right: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #2ecc71;
  color: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
  font-size: 14px;
}

.es-library-badge svg {
  display: block;
  width: 14px;
  height: 14px;
  fill: currentColor;
  flex: 0 0 auto;
}

.es-subscribe-badge {
  position: absolute;
  right: 8px;
  bottom: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  color: rgba(255, 255, 255, 0.92);
  filter: drop-shadow(0 1px 3px rgba(0, 0, 0, 0.75));
  pointer-events: none;
  transition: opacity 0.15s ease;
}

.es-subscribe-badge svg {
  display: block;
  width: 20px;
  height: 20px;
  fill: currentColor;
}

.es-subscribe-badge.subscribed {
  color: #ff4d6d;
}

.es-hover-actions {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  padding: 26px 8px 7px;
  background: linear-gradient(to top, rgba(0, 0, 0, 0.68), rgba(0, 0, 0, 0) 72%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.18s ease;
}

.es-card:hover .es-hover-actions,
.es-card:focus-within .es-hover-actions {
  opacity: 1;
  pointer-events: auto;
}

.es-card:hover .es-subscribe-badge,
.es-card:focus-within .es-subscribe-badge {
  opacity: 0;
}

.es-action-spacer {
  flex: 1;
}

.es-action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.42);
  color: #fff;
  cursor: pointer;
  backdrop-filter: blur(4px);
  transition: background 0.15s ease, transform 0.15s ease;
}

.es-action-btn:hover {
  background: rgba(0, 0, 0, 0.68);
  transform: scale(1.06);
}

.es-action-btn svg {
  display: block;
  width: 18px;
  height: 18px;
  fill: currentColor;
  pointer-events: none;
}

.es-action-btn.subscribed {
  color: #ff4d6d;
}

.es-action-btn:disabled {
  cursor: wait;
  opacity: 0.75;
  transform: none;
}

@media (hover: none) {
  .es-hover-actions {
    opacity: 1;
    pointer-events: auto;
  }

  .es-subscribe-badge {
    display: none;
  }
}

.es-modal-library {
  margin-left: 6px;
  color: #4ade80;
  font-weight: 600;
}

.es-modal-subscribed {
  margin-left: 6px;
  color: #ff5c7a;
  font-weight: 600;
}

.es-card-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 10px 12px;
}

.es-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.es-source-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}

.es-card-title {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
  line-height: 1.35;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.es-card-sub {
  margin: 0;
  font-size: 12px;
  opacity: 0.64;
}

.es-modal {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: rgba(0, 0, 0, 0.6);
  backdrop-filter: blur(4px);
}

.es-modal-panel {
  position: relative;
  width: 100%;
  max-width: 620px;
  max-height: 86vh;
  overflow-y: auto;
  padding: 20px;
  border-radius: 18px;
  background: rgb(var(--v-theme-surface, 24, 26, 34));
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.14);
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.55);
}

.es-modal-close {
  position: absolute;
  top: 10px;
  right: 12px;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
  color: inherit;
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}

.es-modal-head {
  display: flex;
  gap: 16px;
}

.es-modal-poster {
  flex: 0 0 108px;
  width: 108px;
  aspect-ratio: 2 / 3;
  border-radius: 12px;
  overflow: hidden;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.06);
}

.es-modal-poster img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.es-modal-info {
  min-width: 0;
  flex: 1;
}

.es-modal-info h2 {
  margin: 0 0 4px;
  padding-right: 28px;
  font-size: 20px;
  line-height: 1.3;
}

.es-modal-original {
  margin: 0 0 6px;
  font-size: 13px;
  opacity: 0.62;
}

.es-modal-meta {
  margin: 0 0 10px;
  font-size: 13px;
  opacity: 0.78;
}

.es-modal-overview {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  opacity: 0.78;
  display: -webkit-box;
  -webkit-line-clamp: 5;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.es-modal-section-title {
  margin: 20px 0 10px;
  font-size: 15px;
}

.es-source-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.es-source-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.045);
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.08);
}

.es-source-row .es-source-badge {
  flex: 0 0 auto;
  padding: 3px 10px;
  font-size: 12px;
}

.es-source-detail {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.es-source-detail strong {
  font-size: 13.5px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.es-source-detail span {
  font-size: 12px;
  opacity: 0.64;
}

.es-detail-btn {
  flex: 0 0 auto;
  padding: 6px 14px;
  border-radius: 10px;
  border: 1px solid rgba(22, 177, 255, 0.55);
  background: rgba(22, 177, 255, 0.14);
  color: #4fc3f7;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.es-detail-btn:hover {
  background: rgba(22, 177, 255, 0.24);
}

.es-feedback {
  margin: 12px 0 0;
  font-size: 13px;
  color: #ffb74d;
}

.es-modal-hint {
  margin: 12px 0 0;
  font-size: 12px;
  opacity: 0.58;
}

.es-site-dialog {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(6px);
}

.es-site-panel {
  width: 100%;
  max-width: 720px;
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 18px;
  background: rgb(var(--v-theme-surface, 24, 26, 34));
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.14);
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.55);
}

.es-site-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px 12px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
}

.es-site-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.es-site-title h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
}

.es-site-close {
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  font-size: 22px;
  line-height: 1;
  opacity: 0.8;
  cursor: pointer;
}

.es-site-close:hover {
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
  opacity: 1;
}

.es-site-body {
  min-height: 0;
  padding: 14px 20px 16px;
  overflow-y: auto;
}

.es-site-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.es-site-all-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border: none;
  border-radius: 999px;
  background: rgba(22, 177, 255, 0.18);
  color: #4fc3f7;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s, color 0.2s;
}

.es-site-all-btn:hover {
  background: rgba(22, 177, 255, 0.28);
}

.es-site-all-btn.clear {
  background: rgba(244, 67, 54, 0.18);
  color: #ef5350;
}

.es-site-all-btn.clear:hover {
  background: rgba(244, 67, 54, 0.28);
}

.es-site-count {
  font-size: 12.5px;
  font-weight: 600;
  opacity: 0.65;
}

.es-site-count.active {
  color: #4fc3f7;
  opacity: 1;
}

.es-site-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.es-site-item {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 11px 12px;
  border-radius: 12px;
  border: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.02);
  color: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.18s, background 0.18s, transform 0.18s;
}

.es-site-item:hover {
  background: rgba(var(--v-theme-on-surface, 255, 255, 255), 0.07);
  border-color: rgba(22, 177, 255, 0.4);
  transform: translateY(-1px);
}

.es-site-item.selected {
  border-color: rgba(22, 177, 255, 0.6);
  background: rgba(22, 177, 255, 0.14);
  color: #4fc3f7;
}

.es-site-check {
  flex: 0 0 auto;
  display: inline-flex;
  width: 18px;
  height: 18px;
  opacity: 0.65;
}

.es-site-item.selected .es-site-check {
  opacity: 1;
}

.es-site-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.es-site-foot {
  display: flex;
  justify-content: flex-end;
  padding: 12px 20px 16px;
  border-top: 1px solid rgba(var(--v-theme-on-surface, 255, 255, 255), 0.1);
}

.es-site-search-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 20px;
  border: none;
  border-radius: 12px;
  background: linear-gradient(135deg, #16b1ff, #6c7bff);
  color: #ffffff;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.2s, transform 0.15s;
}

.es-site-search-btn:hover:not(:disabled) {
  transform: translateY(-1px);
}

.es-site-search-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

@media (max-width: 640px) {
  .es-site-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
