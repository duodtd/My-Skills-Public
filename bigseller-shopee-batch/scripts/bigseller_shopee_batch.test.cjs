// Offline behavior tests. All fetches and browser surfaces are local mocks.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, 'bigseller_shopee_batch.js'), 'utf8');
const clone = (v) => JSON.parse(JSON.stringify(v));

function fixture(options = {}) {
  const rows = options.rows || [
    { id: 1, shopId: 10, shopName: 'A', itemSku: 'SKU1', site: 'TH' },
    { id: 2, shopId: 10, shopName: 'A', itemSku: 'SKU2', site: 'TH' },
    { id: 3, shopId: 20, shopName: 'B', itemSku: 'SKU1', site: 'TH' }
  ];
  const categories = Object.fromEntries(rows.map((r) => [r.id, '100']));
  const products = Object.fromEntries(rows.map((r) => [r.id, {
    ...clone(r), status: 'draft', productExtra: { brand: 'Original' },
    productText: { attributes: 'KEEP_ATTRIBUTES', logistics: '[]', description: 'KEEP_DESCRIPTION' }
  }]));
  const calls = [];
  const storage = new Map();
  const channels = { 10: [{ logisticId: 7000 }, { logisticId: 70126 }], 20: [{ logisticId: 7001 }, { logisticId: 7002 }] };
  const f = { rows, categories, products, calls, storage, channels, hook: null, timerSleeps: [] };
  const response = (data) => ({ ok: true, status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify(data) });
  const makeContext = () => {
    const context = vm.createContext({
      console: { log() {}, info() {}, error() {} }, URLSearchParams, AbortController,
      setTimeout(fn, ms) { if (ms === 20000) return 0; f.timerSleeps.push(ms); return setTimeout(fn, 0); },
      clearTimeout(id) { if (id) clearTimeout(id); },
      sessionStorage: { getItem: (k) => storage.get(k) || null, setItem: (k, v) => storage.set(k, v) },
      location: { hostname: 'www.bigseller.pro', pathname: '/web/listing/shopee/index.htm', href: 'https://www.bigseller.pro/web/listing/shopee/index.htm?bsStatus=1' },
      document: { querySelectorAll: () => [] },
      fetch: async (url, init) => {
        assert.ok(url.startsWith('/api/v1/product/listing/shopee/'));
        const endpoint = url.split('/shopee/')[1];
        const call = { endpoint, method: init.method, body: init.body };
        calls.push(call);
        if (f.hook) {
          const result = await f.hook(call);
          if (result !== undefined) return response(result);
        }
        if (endpoint.startsWith('draft.json?')) return response({ code: 0, data: { page: { rows: clone(rows), totalSize: rows.length, totalPage: 1 } } });
        if (endpoint === 'aggregationCat.json') {
          assert.equal(init.body.get('site'), 'TH');
          const groups = {};
          for (const id of init.body.get('ids').split(',')) {
            const cat = categories[id] || '无分类';
            (groups[cat] ||= { idList: [] }).idList.push(id);
          }
          return response({ code: 0, data: groups });
        }
        if (endpoint === 'getLogisticsByShops.json') return response({ code: 0, data: clone(channels) });
        if (endpoint === 'draft/attribute/saveOrUpdate.json') {
          const edit = JSON.parse(init.body.get('editVos'));
          assert.equal(edit.attributes, null);
          assert.equal(edit.hasCategory, true);
          assert.match(edit.categoryId, /^[1-9]\d*$/);
          assert.deepEqual(Object.keys(edit).sort(), ['attributes', 'brand', 'categoryId', 'hasCategory', 'id']);
          products[edit.id].productExtra.brand = edit.brand;
          return response({ code: 0 });
        }
        if (endpoint === 'draft/batch/updateProductLogistics.json') {
          const payload = JSON.parse(init.body);
          for (const shop of payload.editShopLogisticDtos) for (const id of shop.productIds) products[id].productText.logistics = shop.logistics;
          return response({ code: 0 });
        }
        const match = endpoint.match(/^draft\/edit\/(\d+)\.json$/);
        if (match) return response({ code: 0, data: { product: clone(products[match[1]]) } });
        assert.fail(`Unexpected endpoint: ${endpoint}`);
      }
    });
    context.window = context;
    context.getComputedStyle = (n) => ({ display: n.display || 'block', visibility: n.visibility || 'visible' });
    vm.runInContext(source, context);
    f.context = context;
    f.run = (args) => context.runBigSellerShopeeBatch(args);
    return context;
  };
  f.reload = makeContext;
  f.writes = () => calls.filter((c) => /saveOrUpdate|updateProductLogistics/.test(c.endpoint));
  f.events = () => calls.filter((c) => /saveOrUpdate|updateProductLogistics|draft\/edit\//.test(c.endpoint)).map((c) => {
    if (c.endpoint.includes('saveOrUpdate')) return `brand:${JSON.parse(c.body.get('editVos')).id}`;
    if (c.endpoint.includes('updateProductLogistics')) return `logistics:${JSON.parse(c.body).editShopLogisticDtos[0].shopId}`;
    return `read:${c.endpoint.match(/edit\/(\d+)/)[1]}`;
  });
  makeContext();
  return f;
}

test('preview is read-only and cached; legacy boolean cannot bypass category checks', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  const count = f.calls.length;
  await f.run({ apply: false });
  assert.equal(f.calls.length, count);
  const r = await f.run({ apply: true, batchId: p.batchId, requiredAttributesChecked: true });
  assert.equal(r.state, 'partial');
  assert.equal(f.writes().length, 0);
  assert.equal(r.blocked.length, 2);
});

test('all stores write serially before any routine sample; single available channel sufficient', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3', 'logistics:20', 'read:1', 'read:3']);
  assert.equal(f.calls.filter((c) => c.endpoint === 'getLogisticsByShops.json').length, 1);
  for (const p of Object.values(f.products)) {
    assert.equal(p.productText.attributes, 'KEEP_ATTRIBUTES');
    assert.equal(p.productText.description, 'KEEP_DESCRIPTION');
    const logistics = JSON.parse(p.productText.logistics);
    assert.equal(logistics.filter((c) => c.enabled).length, 1);
    assert.equal(logistics.find((c) => c.enabled).is_free, 0);
  }
});

test('maxShops and tab reload resume without repeating completed writes or samples', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'], maxShops: 1 });
  assert.equal(r.state, 'partial');
  assert.equal(r.verificationDeferred, true);
  assert.equal(r.verification.sampledShops, 0);
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10']);
  f.reload();
  r = await f.run({ apply: true, batchId: p.batchId, maxShops: 1 });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3', 'logistics:20', 'read:1', 'read:3']);
  const before = f.events();
  await f.run({ apply: true, batchId: p.batchId });
  assert.deepEqual(f.events(), before);
  const saved = [...f.storage.values()].join('');
  assert.ok(!saved.includes('KEEP_DESCRIPTION'));
  assert.ok(!saved.includes('KEEP_ATTRIBUTES'));
});

test('busy logistics retry only the current store logistics', async () => {
  const f = fixture();
  let busy = true;
  f.hook = (c) => {
    if (c.endpoint.includes('updateProductLogistics') && busy) { busy = false; return { code: -1, msg: '任务正在执行' }; }
  };
  const p = await f.run({ apply: false });
  await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'], maxShops: 1 });
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'logistics:10']);
  assert.deepEqual(f.timerSleeps, [10000]);
});

test('explicit brand rejection resumes at failed product', async () => {
  const f = fixture();
  let fail = true;
  f.hook = (c) => {
    if (c.endpoint.includes('saveOrUpdate') && JSON.parse(c.body.get('editVos')).id === 2 && fail) { fail = false; return { code: 123, msg: 'rejected' }; }
  };
  const p = await f.run({ apply: false });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'brand_stopped');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2']);
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'complete_sampled');
  assert.equal(f.events().filter((e) => e === 'brand:1').length, 1);
  assert.equal(f.events().filter((e) => e === 'brand:2').length, 2);
});

test('unknown brand outcome never blindly retries, including after reload/new preview', async () => {
  const f = fixture();
  let fail = true;
  f.hook = (c) => { if (c.endpoint.includes('saveOrUpdate') && fail) { fail = false; throw new Error('transport lost'); } };
  const p = await f.run({ apply: false });
  await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  f.reload();
  await assert.rejects(f.run({ apply: false, newBatch: true }), /未确认请求/);
  let r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'brand_stopped');
  assert.deepEqual(f.events(), ['brand:1', 'read:1']);
  f.products[1].productExtra.brand = 'NoBrand';
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'complete_sampled');
  assert.equal(f.events().filter((e) => e === 'brand:1').length, 1);
});

test('accepted async logistics mismatch only rechecks sample, never resubmits', async () => {
  const f = fixture();
  let submitted;
  f.hook = (c) => {
    if (c.endpoint.includes('updateProductLogistics')) { submitted = JSON.parse(c.body).editShopLogisticDtos[0]; return { code: 0 }; }
  };
  const p = await f.run({ apply: false, shopIds: [10] });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'awaiting_verification');
  f.reload();
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'awaiting_verification');
  for (const id of submitted.productIds) f.products[id].productText.logistics = submitted.logistics;
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'complete_sampled');
  assert.equal(f.events().filter((e) => e.startsWith('logistics:')).length, 1);
  assert.ok(!f.events().includes('brand:3'));
});

test('unknown logistics outcome is read-only reconciled', async () => {
  const f = fixture();
  f.hook = (c) => { if (c.endpoint.includes('updateProductLogistics')) throw new Error('network lost'); };
  const p = await f.run({ apply: false });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'logistics_stopped');
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'awaiting_verification');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'read:1']);
});

test('missing category skipped without blocking safe products; invalid category never sent', async () => {
  const f = fixture();
  f.categories[1] = '无分类';
  const p = await f.run({ apply: false });
  assert.equal(p.fatalIssues[0].type, 'missing_category');
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'partial');
  assert.deepEqual(f.events(), ['brand:2', 'logistics:10', 'brand:3', 'logistics:20', 'read:2', 'read:3']);
});

test('shop without either target channel is skipped; other shop completes', async () => {
  const f = fixture();
  f.channels[10] = [{ logisticId: 7002 }];
  const p = await f.run({ apply: false });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'partial');
  assert.deepEqual(f.events(), ['brand:3', 'logistics:20', 'read:3']);
});

test('changed category invalidates only affected progress and requires new check', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  f.categories[1] = '200';
  const before = f.events().length;
  let r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'category_changed');
  assert.deepEqual(clone(r.categoriesToCheck), ['200']);
  assert.equal(f.events().length, before);
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'partial');
  assert.equal(f.events().length, before);
  r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['200'] });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events().slice(before), ['brand:1', 'logistics:10', 'read:1']);
});

test('scope changes stop without writes and do not silently enroll new drafts', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  f.rows.push({ id: 4, shopId: 10, itemSku: 'NEW', site: 'TH' });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'scope_changed');
  assert.equal(f.writes().length, 0);
});

test('already-correct values skip writes without full detail reads', async () => {
  const f = fixture();
  const correct = [{ logistic_id: 7000, enabled: true, is_free: 0 }, { logistic_id: 70126, enabled: false }];
  for (const row of f.rows.filter((r) => r.shopId === 10)) {
    row.productExtra = f.products[row.id].productExtra = { brand: 'NoBrand' };
    row.productText = { logistics: JSON.stringify(correct) };
    f.products[row.id].productText.logistics = row.productText.logistics;
  }
  const p = await f.run({ apply: false, shopIds: [10] });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events(), ['read:1']);
});

test('only visible mandatory labels count; missing or collapsed modal is not scanned', () => {
  const f = fixture();
  const node = (text, extra = {}) => ({ textContent: text, getAttribute: () => '', getClientRects: () => [1], ...extra });
  const labels = [node('Brand *'), node('Product Type *'), node('TIS *', { getClientRects: () => [] }), node('FDA *', { visibility: 'hidden' })];
  const wrapper = node('', { querySelectorAll: (selector) => selector.startsWith('dt') ? [node('Category A')] : labels });
  f.context.document.querySelectorAll = () => [wrapper];
  let scan = f.context.scanBigSellerRequiredAttributes();
  assert.equal(scan.status, 'scanned');
  assert.deepEqual(clone(scan.otherRequiredAttributes), ['Product Type']);
  wrapper.display = 'none';
  assert.equal(f.context.scanBigSellerRequiredAttributes().status, 'not_scanned');
  wrapper.display = 'block';
  labels.splice(0);
  assert.equal(f.context.scanBigSellerRequiredAttributes().status, 'not_scanned');
});

test('pagination inconsistency stops before any mutation', async () => {
  const f = fixture();
  f.hook = (c) => c.endpoint.startsWith('draft.json?') ? { code: 0, data: { page: { rows: clone(f.rows), totalSize: 99, totalPage: 1 } } } : undefined;
  await assert.rejects(f.run({ apply: false }), /分页数量不一致/);
  assert.equal(f.writes().length, 0);
});

test('write-ahead checkpoint storage failure stops before mutation', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  const persist = f.context.sessionStorage.setItem;
  f.context.sessionStorage.setItem = (k, v) => { if (v.includes('inflight')) throw new Error('quota exceeded'); persist(k, v); };
  await assert.rejects(f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] }), /quota exceeded/);
  assert.equal(f.writes().length, 0);
});

test('malformed mutation response is unknown, not successful or auto-retryable', async () => {
  const f = fixture();
  f.hook = (c) => c.endpoint.includes('saveOrUpdate') ? null : undefined;
  const p = await f.run({ apply: false });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'brand_stopped');
  assert.equal(r.brand.issues[0].status, 'unknown');
  await f.run({ apply: true, batchId: p.batchId });
  assert.deepEqual(f.events(), ['brand:1', 'read:1']);
});

test('both available target channels are enabled and managed express channels disabled', async () => {
  const f = fixture();
  f.channels[10] = [7000, 7001, 70126, 7002].map((logisticId) => ({ logisticId }));
  const p = await f.run({ apply: false, shopIds: [10] });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'complete_sampled');
  const channels = JSON.parse(f.products[1].productText.logistics);
  assert.deepEqual(channels.filter((c) => c.enabled).map((c) => c.logistic_id).sort(), [7000, 7001]);
  assert.ok(channels.filter((c) => c.enabled).every((c) => c.is_free === 0));
  assert.deepEqual(channels.filter((c) => !c.enabled).map((c) => c.logistic_id).sort(), [7002, 70126]);
});

test('identity mismatch in final verification is reported, never called complete', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  f.products[1].status = 'active';
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'awaiting_verification');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3', 'logistics:20', 'read:1']);
});

test('cached preview cannot ignore requested scope, and rebuilding preserves prior scope', async () => {
  const f = fixture();
  await f.run({ apply: false });
  await assert.rejects(f.run({ apply: false, shopIds: [10] }), /范围与缓存批次不同/);
  await f.run({ apply: false, newBatch: true, shopIds: [10] });
  const p = await f.run({ apply: false, newBatch: true });
  assert.equal(p.total, 2);
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'complete_sampled');
  assert.ok(!f.events().includes('brand:3'));
});

test('second store failure preserves first submission; retry finishes writes before samples', async () => {
  const f = fixture();
  let fail = true;
  f.hook = (c) => {
    if (c.endpoint.includes('saveOrUpdate') && JSON.parse(c.body.get('editVos')).id === 3 && fail) { fail = false; return { code: 123, msg: 'rejected' }; }
  };
  const p = await f.run({ apply: false });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'brand_stopped');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3']);
  f.reload();
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3', 'brand:3', 'logistics:20', 'read:1', 'read:3']);
});

test('final mismatches collected after all submissions; retry reads only failed samples', async () => {
  const f = fixture();
  let submitted;
  f.hook = (c) => {
    if (c.endpoint.includes('updateProductLogistics')) {
      const shop = JSON.parse(c.body).editShopLogisticDtos[0];
      if (shop.shopId === 10) { submitted = shop; return { code: 0 }; }
    }
  };
  const p = await f.run({ apply: false });
  let r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'awaiting_verification');
  assert.equal(r.verification.sampledShops, 1);
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'brand:3', 'logistics:20', 'read:1', 'read:3']);
  const before = f.events().length;
  for (const id of submitted.productIds) f.products[id].productText.logistics = submitted.logistics;
  f.reload();
  r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.state, 'complete_sampled');
  assert.deepEqual(f.events().slice(before), ['read:1']);
});

test('final scope audit detects same-count replacement during writes', async () => {
  const f = fixture();
  f.hook = (c) => {
    if (c.endpoint.includes('updateProductLogistics') && JSON.parse(c.body).editShopLogisticDtos[0].shopId === 20) f.rows[0] = { ...f.rows[0], id: 999 };
  };
  const p = await f.run({ apply: false });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'scope_changed');
  assert.equal(r.verification.sampledShops, 0);
  assert.ok(!f.events().some((e) => e.startsWith('read:')));
});

test('final category audit detects category change during writes', async () => {
  const f = fixture();
  f.hook = (c) => { if (c.endpoint.includes('updateProductLogistics')) f.categories[1] = '200'; };
  const p = await f.run({ apply: false });
  const r = await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  assert.equal(r.state, 'context_changed_with_pending_request');
  assert.deepEqual(clone(r.changedProductIds), [1]);
  assert.ok(!f.events().some((e) => e.startsWith('read:')));
});

test('v2.0 progress upgrades without losing accepted or unknown requests', async () => {
  const f = fixture();
  const p = await f.run({ apply: false });
  await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'], maxShops: 1 });
  for (const [key, value] of f.storage) {
    const state = JSON.parse(value);
    state.version = '2.0.0';
    f.storage.set(key, JSON.stringify(state));
  }
  f.reload();
  const r = await f.run({ apply: true, batchId: p.batchId });
  assert.equal(r.version, '2.1.0');
  assert.equal(r.state, 'complete_sampled');
  assert.equal(f.events().filter((e) => e === 'logistics:10').length, 1);
  assert.equal(f.events().filter((e) => e === 'brand:1').length, 1);
});

test('unresolved logistics remains an exception barrier across repeated resumes', async () => {
  const f = fixture();
  f.hook = (c) => { if (c.endpoint.includes('updateProductLogistics')) throw new Error('transport lost'); };
  const p = await f.run({ apply: false });
  await f.run({ apply: true, batchId: p.batchId, checkedCategoryIds: ['100'] });
  for (let i = 0; i < 2; i++) {
    f.reload();
    const r = await f.run({ apply: true, batchId: p.batchId });
    assert.equal(r.state, 'awaiting_verification');
    assert.ok(r.shops[0].progress.outcomeUnknown);
  }
  assert.deepEqual(f.events(), ['brand:1', 'brand:2', 'logistics:10', 'read:1', 'read:1']);
});
