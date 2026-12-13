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
    marketQuery: ref(''), marketRarity: ref(''),
    window: { confirm: () => confirmed }, fmt: String,
    notify: (...args) => notices.push(args),
    req: async (...args) => { calls.push(args); return {success: true, data: {asks: [{price: 5}], bids: [], recentTrades: []}}; },
    loadDup: async () => { calls.push(['loadDup']); },
    encodeURIComponent,
  };
  vm.createContext(ctx);
  vm.runInContext(between('async function loadMyOrders()', 'async function loadTrades()'), ctx);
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
  console.log('Manual cancellation and market detail safeguards verified');
}
main().catch(err => { console.error(err); process.exitCode = 1; });
