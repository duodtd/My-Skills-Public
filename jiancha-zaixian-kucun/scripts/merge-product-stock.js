/* Load in the authenticated browser; request must use the shared rate limiter.
 * This file makes no requests until a caller explicitly invokes process(). */
(function (root) {
  'use strict';
  const assert = (ok, message) => { if (!ok) throw new Error(message); };
  const id = value => Number.isSafeInteger(value) && value > 0;
  const stock = value => Number.isSafeInteger(value) && value >= 0;

  function prepare(detail, targets, context) {
    assert(id(context.productId) && id(context.shopId) && id(context.warehouseId), 'Invalid product scope');
    assert(typeof context.batchId === 'string' && context.batchId.length > 0, 'Missing batch ID');
    assert(detail.id === context.productId, 'Product identity mismatch');
    assert(detail.hasVariation === 1 && detail.multiLocation === false, 'Unsupported product shape');
    assert(Array.isArray(detail.data) && detail.data.length > 0, 'Missing complete detail');
    assert(Array.isArray(targets), 'Missing targets');
    const rows = detail.data;
    const internalIds = new Set(), platformIds = new Set();
    for (const row of rows) {
      assert(id(row.variationId) && id(row.skuId), 'Invalid variant identity');
      assert(!internalIds.has(row.variationId) && !platformIds.has(row.skuId), 'Duplicate variant identity');
      internalIds.add(row.variationId); platformIds.add(row.skuId);
      assert(typeof row.sku === 'string' && row.sku.length > 0, 'Invalid SKU');
      assert(stock(row.stock) && typeof row.price === 'number' && Number.isFinite(row.price) && row.price >= 0, 'Invalid stock or price');
    }
    const chosen = new Map();
    for (const target of targets) {
      assert(target.batchId === context.batchId && target.productId === context.productId && target.shopId === context.shopId && target.warehouseId === context.warehouseId, 'Target scope mismatch');
      assert(stock(target.available) && typeof target.checkedAt === 'string' && Number.isFinite(Date.parse(target.checkedAt)), 'Invalid warehouse snapshot');
      assert(typeof target.sku === 'string', 'Invalid target SKU');
      const matches = rows.filter(row => row.sku === target.sku);
      assert(matches.length === 1, 'Missing or ambiguous target SKU');
      const row = matches[0];
      assert(target.variationId === row.variationId && target.skuId === row.skuId, 'Target variant identity mismatch');
      const prior = chosen.get(row.variationId);
      assert(!prior || prior.available === target.available, 'Conflicting warehouse targets');
      chosen.set(row.variationId, {...target, oldStock: row.stock});
    }
    const selected = [...chosen.values()];
    const changed = selected.filter(row => row.oldStock !== row.available);
    const equal = selected.filter(row => row.oldStock === row.available);
    const before = rows.map(row => ({variationId: row.variationId, skuId: row.skuId, sku: row.sku, price: row.price, stock: row.stock}));
    const stockData = changed.length ? [{id: detail.id, data: rows.map(row => ({
      variationId: row.variationId, price: row.price,
      stock: chosen.has(row.variationId) ? chosen.get(row.variationId).available : row.stock
    }))}] : [];
    return {context: {...context}, changed, equal, before, stockData};
  }

  function verify(detail, plan) {
    if (detail.id !== plan.context.productId || !Array.isArray(detail.data)) return {status: 'needs_review', reason: 'Product identity or detail missing'};
    const changed = new Map(plan.changed.map(row => [row.variationId, row]));
    const targets = plan.changed.map(target => {
      const matches = detail.data.filter(row => row.variationId === target.variationId && row.skuId === target.skuId && row.sku === target.sku);
      return {sku: target.sku, variationId: target.variationId, target: target.available,
        stock: matches.length === 1 ? matches[0].stock : null,
        status: matches.length === 1 && matches[0].stock === target.available ? 'verified' : 'needs_review'};
    });
    const preserved = detail.data.length === plan.before.length && plan.before.every(old => {
      const matches = detail.data.filter(row => row.variationId === old.variationId && row.skuId === old.skuId && row.sku === old.sku);
      return matches.length === 1 && matches[0].price === old.price && (changed.has(old.variationId) || matches[0].stock === old.stock);
    });
    return {status: targets.every(row => row.status === 'verified') && preserved ? 'verified' : 'needs_review', targets, preserved};
  }

  function createProcessor({request, record}) {
    assert(typeof request === 'function' && typeof record === 'function', 'Missing request or durable journal adapter');
    const busy = new Set();
    let sequence = 0;
    async function process(context, resolveTargets) {
      assert(id(context.productId) && id(context.shopId) && id(context.warehouseId), 'Invalid product scope');
      assert(typeof context.batchId === 'string' && context.batchId.length > 0 && typeof resolveTargets === 'function', 'Missing batch or target resolver');
      const key = `${context.shopId}:${context.productId}`;
      assert(!busy.has(key), 'Product already in flight');
      busy.add(key);
      try {
        const detail = await request(`/api/v1/product/listing/shopee/getProductStockAndPrice.json?id=${context.productId}`);
        // Resolve only exact SKUs already in the authorized batch and its current warehouse snapshot.
        const plan = prepare(detail, await resolveTargets(detail, context), context);
        if (!plan.changed.length) {
          await record({status: 'equal', plan});
          return {status: 'equal', plan};
        }
        const attemptId = `${context.batchId}:${key}:${Date.now()}:${++sequence}`;
        // Await persistence before submitting, so interruption cannot erase an uncertain write.
        await record({status: 'pending', attemptId, plan});
        let status, error;
        try {
          await request('/api/v1/product/listing/shopee/modifyStockAndPrice.json', {
            method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
            body: new URLSearchParams({stockData: JSON.stringify(plan.stockData)}).toString()
          });
          status = 'accepted_pending_readback';
        } catch (cause) {
          status = 'unknown_pending_readback'; error = String(cause);
        }
        const result = {status, attemptId, plan, ...(error ? {error} : {})};
        await record(result);
        return result;
      } finally { busy.delete(key); }
    }
    return {process};
  }

  const api = {prepare, verify, createProcessor};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.BigSellerStockMerge = api;
})(globalThis);
