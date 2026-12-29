import assert from 'node:assert/strict'
import test from 'node:test'
import { setImmediate as flush } from 'node:timers/promises'
import * as vue from 'vue'
import * as entry from '../../../plugins.v3/exploreservicesselfuse/dist/assets/remoteEntry.js'

function node(type, text = '') {
  return Object.assign(new EventTarget(), {
    type, text, children: [], props: {}, parentElement: null, style: {},
    getBoundingClientRect() {
      const top = this.top ?? 6000
      this.top = 6000 // 每次进入视口只触发一页
      return { top }
    },
  })
}

function remove(el) {
  const siblings = el.parentElement?.children
  if (siblings) siblings.splice(siblings.indexOf(el), 1)
  el.parentElement = null
}

const renderer = vue.createRenderer({
  createElement: type => node(type),
  createText: text => node('#text', text),
  createComment: text => node('#comment', text),
  setText(el, text) { el.text = text },
  setElementText(el, text) {
    el.text = text
    el.children.length = 0
  },
  patchProp(el, key, prev, value) { el.props[key] = value },
  insert(el, parent, anchor) {
    remove(el)
    el.parentElement = parent
    const list = parent.children
    list.splice(anchor ? list.indexOf(anchor) : list.length, 0, el)
  },
  remove,
  parentNode: el => el.parentElement,
  nextSibling(el) {
    const list = el.parentElement.children
    return list[list.indexOf(el) + 1] ?? null
  },
})

// 联邦入口会插入样式链接，内存节点不加载任何资源。
globalThis.document = { createElement: node, head: { appendChild() {} } }
entry.init({ vue: { [vue.version]: { get: async () => () => vue } } })
const AppPage = (await entry.get('./AppPage'))()
const nodes = el => [el, ...el.children.flatMap(nodes)]
const button = (root, text) => nodes(root).find(el => el.type === 'button' && el.text.trim() === text)
const labeled = (root, label, type = 'span') => nodes(root).find(el => el.type === type && el.props['aria-label'] === label)

async function click(el) {
  assert.ok(el, '找不到待点击的节点')
  el.props.onClick(new Event('click'))
  await flush()
}

async function search(root, keyword) {
  const input = nodes(root).find(el => el.props.type === 'search')
  input.value = keyword
  input.dispatchEvent(new Event('input'))
  nodes(root).find(el => el.type === 'form').props.onSubmit(new Event('submit'))
  await flush()
}

function searchItem(media_source, media_id, type, media = {}) {
  const title = `作品${media_id}`
  const source = { media_source, media_id, title, type, media }
  return { key: `${media_source}:${media_id}`, title, type, sources: [source] }
}

function movies(page, count = 20) {
  return Array.from({ length: count }, (_, i) => {
    const id = String((page - 1) * 20 + i + 1)
    return { media_source: 'themoviedb', media_id: id, title: `影片${id}`, type: '电影' }
  })
}

function openDocument() {
  globalThis.window = Object.assign(new EventTarget(), {
    innerHeight: 700, getComputedStyle: el => el.style, setTimeout,
  })
}
test.beforeEach(openDocument)

async function mountPage(t, { browse = movies, waitForStatus, items, status, subscribe } = {}) {
  const root = node('root')
  const pluginId = 'ExploreServicesSelfUse'
  const pages = []
  const searches = []
  const queries = []
  const details = []
  const subscriptions = []
  const cancellations = []
  let observer
  globalThis.IntersectionObserver = class {
    constructor(callback) {
      this.callback = callback
      observer = this
    }
    observe(el) { this.target = el }
    unobserve() { this.target = null }
    disconnect() { this.target = null }
  }
  const api = {
    async get(path, { params } = {}) {
      if (path === 'media/source' || path === 'discover/source') return []
      if (path === `plugin/${pluginId}/search`) {
        searches.push(params)
        return { success: true, data: { items } }
      }
      assert.ok(['discover/tmdb_movies', 'discover/douban_movies'].includes(path), path)
      pages.push(params.page)
      return browse(params.page)
    },
    async post(path, body) {
      if (path === 'subscribe/') {
        subscriptions.push(body)
        return subscribe(body)
      }
      assert.equal(path, 'media/status')
      queries.push(...body)
      if (status) return status(body)
      await waitForStatus
      return { success: true, data: body.map(q => ({ item_id: q.media_id, subscribed: true })) }
    },
    async delete(path, { params }) {
      cancellations.push({ path, params })
      return { success: true }
    },
  }
  const hostSdk = subscribe && {
    media: { detail(media) { details.push(media) } },
    subscriptions: { create() {} },
    ui: { confirm: async () => true },
  }
  const app = renderer.createApp(AppPage, { api, pluginId, hostSdk })
  app.mount(root)
  const unmount = () => { if (root.children.length) app.unmount() }
  t.after(unmount)
  await flush()
  return {
    root, pages, searches, queries, details, subscriptions, cancellations, unmount,
    get queried() { return queries.map(q => q.media_id) },
    cards: () => nodes(root).filter(el => el.type === 'article'),
    retry: () => button(root, '重试'),
    async more() {
      const target = observer.target
      if (!target) return
      target.top = 600
      observer.callback([{ target, isIntersecting: true }])
      await flush()
    },
  }
}

test('联邦入口可以加载并渲染配置页', async () => {
  const root = node('root')
  const app = renderer.createApp((await entry.get('./Config'))())
  app.mount(root)
  assert.ok(button(root, '保存'))
  app.unmount()
})

test('首屏 20 部，连续翻到 60 部时每部只查一次状态，延迟响应全部生效', async t => {
  const gate = Promise.withResolvers()
  const page = await mountPage(t, { waitForStatus: gate.promise })
  assert.deepEqual(page.pages, [1])
  assert.equal(page.cards().length, 20)
  assert.equal(page.queried.length, 20)
  await page.more()
  await page.more()
  assert.deepEqual(page.pages, [1, 2, 3])
  assert.equal(page.cards().length, 60)
  gate.resolve()
  await flush()
  assert.deepEqual(new Set(page.queried), new Set(movies(1, 60).map(m => m.media_id)))
  const marked = page.cards().filter(card => {
    const labels = nodes(card).map(el => el.props['aria-label'])
    return labels.includes('本地影视库已有') && labels.includes('已订阅')
  })
  assert.deepEqual({ queries: page.queried.length, marked: marked.length }, { queries: 60, marked: 60 })
})

test('第四页 success:false 保留已有卡片，点击重试仍请求第四页', async t => {
  let failed = false
  function browse(number) {
    if (number !== 4 || failed) return movies(number)
    failed = true
    return { success: false, message: '第四页失败', data: [] }
  }
  const page = await mountPage(t, { browse })
  await page.more()
  await page.more()
  await page.more()
  assert.deepEqual(page.pages, [1, 2, 3, 4])
  assert.equal(page.cards().length, 60)
  const retry = page.retry()
  assert.ok(retry, '翻页失败时应显示重试按钮')
  retry.props.onClick()
  await flush()
  assert.deepEqual(page.pages, [1, 2, 3, 4, 4])
  assert.equal(page.cards().length, 80)
  assert.ok(!page.retry())
})

test('正常空页结束翻页，保留结果且不提示重试', async t => {
  const page = await mountPage(t, { browse: n => n === 1 ? movies(n) : [] })
  await page.more()
  await page.more()
  assert.deepEqual(page.pages, [1, 2])
  assert.equal(page.cards().length, 20)
  assert.ok(!page.retry())
})

test('卸载后首批状态返回，不再发起下一批', async t => {
  const gate = Promise.withResolvers()
  const page = await mountPage(t, { browse: () => movies(1, 60), waitForStatus: gate.promise })
  const sent = page.queried.length
  assert.ok(sent > 0 && sent < 60, '应有待查询的下一批影片')
  page.unmount()
  gate.resolve()
  await flush()
  assert.equal(page.queried.length, sent)
})

test('禁用 sessionStorage 时同文档返回仍可继续翻页，整页刷新则从第一页开始', async t => {
  Object.defineProperty(globalThis, 'sessionStorage', {
    configurable: true,
    get() { throw new DOMException('禁止存储', 'SecurityError') },
  })
  t.after(() => { delete globalThis.sessionStorage })
  const original = await mountPage(t)
  await original.more()
  original.unmount()
  const back = await mountPage(t)
  assert.deepEqual(back.pages, [])
  assert.equal(back.cards().length, 40)
  await back.more()
  assert.deepEqual(back.pages, [3])
  assert.equal(back.cards().length, 60)
  back.unmount()
  openDocument()
  const fresh = await mountPage(t)
  assert.deepEqual(fresh.pages, [1])
  assert.equal(fresh.cards().length, 20)
})

test('关键词搜索先查当前来源和类型的状态，本地切换只补查新显示的作品', async t => {
  const items = [
    searchItem('themoviedb', '101', '电影'),
    searchItem('douban', '102', '电影'),
    searchItem('douban', '103', '电视剧'),
  ]
  const page = await mountPage(t, { browse: () => [], items })
  const titles = () => page.cards().map(card => nodes(card).find(el => el.type === 'h2').text)
  await click(button(page.root, '豆瓣'))
  await search(page.root, '作品')
  assert.deepEqual(titles(), ['作品102'])
  assert.deepEqual(page.queried, ['102'])
  await click(button(page.root, '电视剧'))
  assert.deepEqual(titles(), ['作品103'])
  assert.deepEqual(page.queried, ['102', '103'])
  await click(button(page.root, '电影'))
  await click(button(page.root, 'TheMovieDb'))
  assert.deepEqual(titles(), ['作品101'])
  assert.deepEqual(page.queried, ['102', '103', '101'])
  assert.deepEqual(page.searches, [{ keyword: '作品' }])
  assert.deepEqual(page.pages, [1, 1])
})

test('MusicBrainz 专辑详情保留艺人，状态、订阅和取消订阅沿用同一专辑身份', async t => {
  const album = { music_type: 'album', artist: '甲', total_tracks: 10 }
  const item = searchItem('musicbrainz', 'album-1', '音乐', album)
  const page = await mountPage(t, {
    browse: () => [],
    items: [{ ...item, is_music: true, music_type: 'album', total_tracks: 10 }],
    status: () => [{ subscribed: false }],
    subscribe: () => ({ success: true }),
  })
  await search(page.root, '作品')
  await click(button(page.root, 'MusicBrainz'))
  assert.equal(page.cards().length, 1)
  await click(page.cards()[0])
  await click(labeled(page.cards()[0], '订阅', 'button'))
  await click(labeled(page.cards()[0], '已订阅', 'button'))
  assert.ok(labeled(page.cards()[0], '未订阅'))
  const [detail] = page.details
  const [query] = page.queries
  const [subscription] = page.subscriptions
  const [cancel] = page.cancellations
  assert.equal(cancel.path, 'subscribe/media/album-1')
  assert.equal(subscription.total_tracks, 10)
  assert.deepEqual([detail.type, query.mtype, subscription.type], ['音乐', '音乐', '音乐'])
  for (const payload of [detail, query, subscription]) assert.equal(payload.media_id, 'album-1')
  for (const payload of [detail, query, subscription, cancel.params]) {
    assert.equal(payload.media_source, 'musicbrainz')
    assert.equal(payload.music_type, 'album')
  }
  assert.equal(detail.artist, '甲')
  assert.equal(detail.total_tracks, 10)
})

test('订阅进行中收到旧状态，不覆盖已点亮的爱心，其他卡片仍更新', async t => {
  const initial = Promise.withResolvers()
  const pending = Promise.withResolvers()
  const page = await mountPage(t, {
    browse: () => movies(1, 2),
    status: () => initial.promise,
    subscribe: () => pending.promise,
  })
  assert.deepEqual(page.queried, ['1', '2'])
  await click(labeled(page.cards()[0], '订阅', 'button'))
  assert.equal(page.subscriptions[0].media_id, '1')
  assert.ok(labeled(page.cards()[0], '已订阅'))
  initial.resolve([{ subscribed: false }, { item_id: '2', subscribed: true }])
  await flush()
  assert.ok(labeled(page.cards()[0], '已订阅'))
  assert.ok(labeled(page.cards()[1], '本地影视库已有'))
  pending.resolve({ success: true })
  await flush()
  assert.ok(labeled(page.cards()[0], '已订阅', 'button'))
  assert.ok(labeled(page.cards()[1], '已订阅'))
})

test('搜索切换来源时仍保留订阅失败触发的单卡重查', async t => {
  const initial = Promise.withResolvers()
  const page = await mountPage(t, {
    browse: () => [],
    items: [searchItem('themoviedb', '101', '电影'), searchItem('themoviedb', '102', '电影')],
    status: batch => batch.length === 2 ? initial.promise : [{ item_id: '101', subscribed: false }],
    subscribe: () => ({ success: false }),
  })
  await search(page.root, '作品')
  await click(labeled(page.cards()[0], '订阅', 'button'))
  await click(button(page.root, '全部来源'))
  assert.deepEqual(page.queried, ['101', '102'])
  initial.resolve([{ subscribed: true }, { item_id: '102', subscribed: true }])
  await flush()
  assert.deepEqual(page.queried, ['101', '102', '101'])
  assert.ok(labeled(page.cards()[0], '未订阅'))
  assert.ok(labeled(page.cards()[0], '本地影视库已有'))
  assert.ok(labeled(page.cards()[1], '已订阅'))
  assert.ok(labeled(page.cards()[1], '本地影视库已有'))
})

for (const nextPageWhilePending of [false, true]) {
  test(`翻页补查失败的首页状态，第二页${nextPageWhilePending ? '先于' : '晚于'}失败返回`, async t => {
    const initial = Promise.withResolvers()
    let calls = 0
    const page = await mountPage(t, {
      status: batch => ++calls === 1 ? initial.promise : batch.map(query => ({ item_id: query.media_id })),
    })
    assert.equal(page.queried.length, 20)
    if (nextPageWhilePending) await page.more()
    initial.resolve({ success: false })
    await flush()
    if (!nextPageWhilePending) {
      assert.equal(calls, 1, '失败后等到翻页再查')
      await page.more()
    }
    assert.deepEqual(page.pages, [1, 2])
    assert.equal(page.cards().filter(card => labeled(card, '本地影视库已有')).length, 40)
    await page.more()
    const counts = new Map()
    for (const id of page.queried) counts.set(id, (counts.get(id) || 0) + 1)
    assert.deepEqual([...counts].sort((a, b) => Number(a[0]) - Number(b[0])),
      movies(1, 60).map(({ media_id }) => [media_id, Number(media_id) <= 20 ? 2 : 1]))
  })
}

test('订阅失败只重查当前卡片，不丢弃旧批次中其他影片的状态', async t => {
  const initial = Promise.withResolvers()
  const refresh = Promise.withResolvers()
  const page = await mountPage(t, {
    browse: () => movies(1, 2),
    status: batch => batch.length === 2 ? initial.promise : refresh.promise,
    subscribe: () => ({ success: false }),
  })
  assert.deepEqual(page.queried, ['1', '2'])
  await click(labeled(page.cards()[0], '订阅', 'button'))
  assert.ok(labeled(page.cards()[0], '未订阅'))
  initial.resolve([{ subscribed: true }, { item_id: '2', subscribed: true }])
  await flush()
  assert.deepEqual(page.queried, ['1', '2', '1'])
  assert.ok(labeled(page.cards()[0], '未订阅'))
  assert.ok(labeled(page.cards()[1], '本地影视库已有'))
  refresh.resolve([{ item_id: '1', subscribed: false }])
  await flush()
  assert.ok(labeled(page.cards()[0], '本地影视库已有'))
  assert.ok(labeled(page.cards()[0], '未订阅'))
  assert.ok(labeled(page.cards()[1], '已订阅'))
})
