// Exercise the shipped handlers with fake API responses; no network calls.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../plugins.v3/mtcardmanager/dist/assets/Workbench-BG5eNb1e.js'), 'utf8');
function between(start, end) {
  const a = source.indexOf(start), b = source.indexOf(end, a + start.length);
  assert(a >= 0 && b > a);
  return source.slice(a, b);
}
const ref = value => ({ value });

async function main() {
  let calls = [], notices = [], confirmed = false;
  const ctx = {
    pending: ref(false), myOrders: ref({ orders: [{orderId: 1}] }),
    myOrdersError: ref(''), myOrdersLoading: ref(false),
    detailVisible: ref(false), detailLoading: ref(false), detailRow: ref(null), detailBook: ref(null),
    buyRow: ref({orderId: 42}), buyVisible: ref(true),
    overviewLoading: ref(false), overview: ref(null), lastSync: ref(''), loaded: ref(false),
    marketQuery: ref(''), marketRarity: ref(''),
    window: { confirm: () => confirmed }, fmt: String,
    notify: (...args) => notices.push(args),
    req: async (...args) => { calls.push(args); return {success: true, data: {asks: [{price: 5}], bids: [], recentTrades: []}}; },
    loadDup: async () => { calls.push(['loadDup']); },
    loadMarket: async () => { calls.push(['loadMarket']); },
    encodeURIComponent,
  };
  vm.createContext(ctx);
  // Exercise the real request adapter, not just the action handlers' fake req().
  const transported = [];
  const apiContext = {
    URLSearchParams,
    props: { api: {
      post: async (...args) => { transported.push(['post', ...args]); return { success: true }; },
      get: async (...args) => { transported.push(['get', ...args]); return { success: true }; },
    } },
  };
  vm.createContext(apiContext);
  vm.runInContext(between('async function req(', 'async function loadStatus()'), apiContext);
  await apiContext.req('sell', 'post', {card_id: 123, net_price: 456});
  assert.equal(transported[0][1], 'plugin/MtCardManager/sell?card_id=123&net_price=456');
  assert.equal(transported[0].length, 2, 'POST arguments must be in the query, not a JSON body');
  await apiContext.req('cancel', 'post', {order_id: 789});
  assert.equal(transported[1][1], 'plugin/MtCardManager/cancel?order_id=789');
  await apiContext.req('buy', 'post', {film_id:'film / 1', rarity:'SR', price:500, provenance:'real'});
  assert.equal(transported[2][1], 'plugin/MtCardManager/buy?film_id=film+%2F+1&rarity=SR&price=500&provenance=real');
  vm.runInContext(between('async function refreshOverview(', 'async function loadDup('), ctx);
  ctx.req = async (...args) => { calls.push(args); return {success:true, data:{_fetched_at:1700000000, _cached:true}}; };
  await ctx.refreshOverview(true);
  assert.equal(calls[0][0], 'overview?refresh=true');
  assert.equal(ctx.lastSync.value, new Date(1700000000 * 1000).toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'
  }));
  assert.match(notices[0][0], /刚刚同步/);
  calls = []; notices = [];
  ctx.req = async (...args) => { calls.push(args); return {success: true, data: {asks: [{price: 5}], bids: [], recentTrades: []}}; };
  vm.runInContext(between('async function loadMyOrders()', 'async function loadTrades('), ctx);
  vm.runInContext(between('async function focusDetail(row)', 'function detailPrice('), ctx);
  await ctx.cancelOne({orderId: 1, filmName: 'Test', rarity: 'R', price: 10});
  assert.equal(calls.length, 0, 'cancel must require confirmation');
  confirmed = true;
  await ctx.cancelOne({orderId: 1, filmName: 'Test', rarity: 'R', price: 10});
  assert.equal(calls[0][0], 'cancel');
  assert.equal(calls[0][1], 'post');
  assert.equal(calls[0][2].order_id, 1);
  assert.equal(calls[1][0], 'loadDup');
  calls = [];
  ctx.req = async () => { throw new Error('network'); };
  await ctx.cancelOne({orderId: 1});
  assert.equal(ctx.myOrders.value, null);
  assert.match(ctx.myOrdersError.value, /结果未知/);
  assert.equal(calls.length, 0);
  await ctx.loadMyOrders();
  assert.equal(ctx.myOrders.value, null);
  assert.match(ctx.myOrdersError.value, /加载失败/);
  calls = [];
  ctx.req = async (...args) => { calls.push(args); return {success: true, data: {asks:[{price:5}],bids:[],recentTrades:[]}}; };
  await ctx.focusDetail({filmId:'id 1',filmName:'Film',rarity:'SR',provenance:'real'});
  assert.match(calls[0][0], /^orderbook\?film_id=id%201&rarity=SR&provenance=real$/);
  assert.equal(ctx.detailVisible.value, true);
  assert.equal(ctx.detailBook.value.asks[0].price, 5);
  calls = [];
  await ctx.focusDetail({filmId:'',rarity:'SR',provenance:'real'});
  assert.equal(calls.length, 0, 'missing card identity must not request another card');
  vm.runInContext(between('async function doBuy()', '// ---------------- 生命周期'), ctx);
  ctx.req = async () => { throw new Error('network'); };
  notices = [];
  await ctx.doBuy();
  assert.match(notices[0][0], /买入结果未知.*勿重复提交/);
  assert.equal(ctx.pending.value, false);
  assert.equal(ctx.buyVisible.value, false);
  assert.equal(calls.length, 0, 'failed buy must not reload the market');
  ctx.manualLoading = ref(false);
  ctx.status = ref({enabled: true});
  ctx.tab = ref('market');
  ctx.mlist = ref({page: 3});
  ctx.marketSearched = ref(false);
  ctx.refreshOverview = async force => calls.push(['overview', force]);
  ctx.loadMlist = async (...args) => calls.push(['market', ...args]);
  ctx.loadMarket = async force => calls.push(['search', force]);
  ctx.loadDup = async force => calls.push(['dup', force]);
  ctx.loadTrades = async force => calls.push(['trades', force]);
  vm.runInContext(between('async function manualRefresh()', '// 从全市场列表点'), ctx);
  await ctx.manualRefresh();
  assert.deepEqual(calls[0], ['overview', true]);
  assert.deepEqual(calls[1], ['market', 3, true]);
  calls = []; ctx.marketSearched.value = true; ctx.marketQuery.value = 'film';
  await ctx.manualRefresh();
  assert.deepEqual(calls[2], ['search', true]);
  calls = []; ctx.tab.value = 'dup';
  await ctx.manualRefresh();
  assert.deepEqual(calls[1], ['dup', true]);
  calls = []; ctx.tab.value = 'trades';
  await ctx.manualRefresh();
  assert.deepEqual(calls[1], ['trades', true]);
  calls = []; ctx.status.value.enabled = false;
  await ctx.manualRefresh();
  assert.equal(calls.length, 0);
  ctx.confirmPrice = ref(456);
  ctx.confirmRow = ref({sellCards: [{cardId: 123, title: 'normal'}]});
  ctx.confirmCustomPrice = ref(null);
  ctx.confirmCount = ref(1);
  ctx.confirmVisible = ref(true);
  ctx.loadDup = async () => {};
  ctx.req = async (...args) => { calls.push(args); return {success: true}; };
  vm.runInContext(between('async function doSell()', '// 撤单改价'), ctx);
  await ctx.doSell();
  assert.equal(calls[0][0], 'sell');
  assert.equal(calls[0][2].card_id, 123);
  assert.equal(calls[0][2].net_price, 456);
  calls = []; notices = [];
  ctx.confirmRow.value = {sellCards: [{cardId: null, title: 'normal'}]};
  await ctx.doSell();
  assert.equal(calls.length, 0, 'missing card ID must not submit a sale');
  assert.match(notices[0][0], /卡片 ID 无效/);
  // 挂单张数可选：预览默认 1 张，确认时只提交所选张数并校验范围。
  ctx.__mf_6 = fn => ({ get value() { return fn(); } });
  ctx.confirmVisible.value = false;
  vm.runInContext(between('function previewSell(', 'async function doSell('), ctx);
  ctx.previewSell({sellCount: 3, sellCards: [{cardId: 11}, {cardId: 12}, {cardId: 13}]});
  assert.equal(ctx.confirmCount.value, 1, 'preview must default to a single card');
  assert.equal(ctx.confirmCustomPrice.value, null);
  assert.equal(ctx.confirmVisible.value, true);
  vm.runInContext(between('const confirmQty =', 'const buyCompare'), ctx);
  const qty = () => vm.runInContext('confirmQty.value', ctx);
  ctx.confirmCount.value = 2;
  assert.equal(qty(), 2);
  ctx.confirmCount.value = 3;
  assert.equal(qty(), 3);
  for (const bad of [0, 4, 1.5, '', 'abc']) {
    ctx.confirmCount.value = bad;
    assert.equal(qty(), 0, `count ${JSON.stringify(bad)} must not yield a quantity`);
  }
  calls = []; notices = [];
  ctx.confirmCount.value = 2;
  ctx.confirmRow.value = {sellCards: [{cardId: 11, title: 'A'}, {cardId: 12, title: 'B'}, {cardId: 13, title: 'C'}]};
  await ctx.doSell();
  assert.deepEqual(calls.map(call => call[2].card_id), [11, 12], 'only the chosen number of cards is listed');
  assert.ok(calls.every(call => call[0] === 'sell' && call[2].net_price === 456));
  assert.match(notices[0][0], /成功 2/);
  for (const bad of [0, 4, 1.5, '', 'abc', null]) {
    calls = []; notices = [];
    ctx.confirmCount.value = bad;
    await ctx.doSell();
    assert.equal(calls.length, 0, `invalid count ${JSON.stringify(bad)} must not submit`);
    assert.match(notices[0][0], /挂单张数/);
  }
  calls = []; notices = [];
  ctx.confirmCount.value = 1;
  ctx.confirmRow.value = {sellCards: []};
  await ctx.doSell();
  assert.equal(calls.length, 0, 'empty sell list must not submit');
  assert.match(notices[0][0], /没有可挂单的卡片/);
  console.log('Manual cancellation and market detail safeguards verified');
}
main().catch(err => { console.error(err); process.exitCode = 1; });
