// BigSeller 泰国站 Shopee 草稿箱批量配置 v2.1.0
// 在以下页面的浏览器上下文加载：
// https://www.bigseller.pro/web/listing/shopee/index.htm?bsStatus=1
//
// 加载脚本本身不会修改数据：
//   const preview = await window.runBigSellerShopeeBatch({ apply: false })
//   await window.runBigSellerShopeeBatch({ apply: true, batchId: preview.batchId,
//     checkedCategoryIds: [...] }) // 实际检查并报告这些分类后，明确授权执行

(() => {
  'use strict';

  const VERSION = '2.1.0';
  const API_BASE = '/api/v1/product/listing/shopee/';
  const LOCK_KEY = '__BIGSELLER_SHOPEE_BATCH_RUNNING__';
  const STATE_KEY = '__BIGSELLER_SHOPEE_BATCH_V2__';
  const CONFIG = Object.freeze({
    site: 'TH',
    pageSize: 300,
    maxPages: 100,
    categoryChunkSize: 150,
    shopChunkSize: 50,
    requestTimeoutMs: 20000,
    logisticsMaxAttempts: 60,
    logisticsBusyWaitMs: 10000,
    logisticsCacheMs: 30 * 60 * 1000
  });

  const CHANNELS = Object.freeze({
    7000: { enabled: true, is_free: 0, fallbackName: 'Standard Delivery - ส่งธรรมดาในประเทศ' },
    7001: { enabled: true, is_free: 0, fallbackName: 'Standard Delivery Bulky - ส่งสินค้าขนาดใหญ่' },
    70126: { enabled: false },
    7002: { enabled: false }
  });
  const TARGET_CHANNEL_IDS = Object.freeze([7001, 7000]);
  const MANAGED_CHANNEL_IDS = Object.freeze([7001, 7000, 70126, 7002]);

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const chunks = (items, size) => {
    const result = [];
    for (let i = 0; i < items.length; i += size) result.push(items.slice(i, i + size));
    return result;
  };
  const responseCode = (value) => value && ['number', 'string'].includes(typeof value.code) && String(value.code).trim() !== '' ? Number(value.code) : NaN;
  const responseMessage = (value) => String(
    (value && (value.msg || value.message || value.errorMsg || value.error)) || ''
  );
  const safeError = (error) => error instanceof Error ? error.message : String(error);

  async function request(path, { method = 'POST', json, form } = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), CONFIG.requestTimeoutMs);
    const headers = {};
    let body;
    if (json !== undefined) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(json);
    } else if (form !== undefined) {
      headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
      body = new URLSearchParams(form);
    }

    try {
      const response = await fetch(API_BASE + path, {
        method,
        credentials: 'same-origin',
        headers,
        body,
        signal: controller.signal
      });
      const contentType = response.headers.get('content-type') || '';
      const text = await response.text();
      if (!response.ok) throw new Error(`${path} HTTP ${response.status}: ${text.slice(0, 200)}`);
      if (/text\/html/i.test(contentType) || /^\s*</.test(text)) {
        throw new Error(`${path} 返回 HTML，登录可能已失效或接口路径已变化`);
      }
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch (_) {
        throw new Error(`${path} 返回的不是 JSON: ${text.slice(0, 200)}`);
      }
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Number.isFinite(responseCode(parsed))) {
        throw new Error(`${path} 响应缺少有效 code，结果未知，不自动重发`);
      }
      return parsed;
    } catch (error) {
      if (error && error.name === 'AbortError') {
        throw new Error(`${path} 请求超过 ${CONFIG.requestTimeoutMs}ms，状态未知，请勿立即重跑`);
      }
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  const postJson = (path, json) => request(path, { json });
  const postForm = (path, form) => request(path, { form });
  const getJson = (path) => request(path, { method: 'GET' });

  function assertApiSuccess(response, label) {
    if (!response || responseCode(response) !== 0) {
      throw new Error(`${label} 失败: ${JSON.stringify(response)}`);
    }
  }

  function assertPageContext() {
    if (typeof window === 'undefined' || typeof location === 'undefined') {
      throw new Error('必须在 BigSeller 登录页面的浏览器上下文执行');
    }
    if (location.hostname !== 'www.bigseller.pro' || !/\/web\/listing\/shopee\//.test(location.pathname)) {
      throw new Error(`页面不正确: ${location.href}`);
    }
  }

  async function fetchAllDrafts() {
    const rowMap = new Map();
    let reportedTotal = null;
    let pageCount = 0;

    for (let pageNo = 1; pageNo <= CONFIG.maxPages; pageNo++) {
      const query = new URLSearchParams({
        pageNo: String(pageNo),
        pageSize: String(CONFIG.pageSize),
        searchType: 'productName',
        searchContent: '',
        inquireType: '0'
      });
      const response = await getJson(`draft.json?${query}`);
      assertApiSuccess(response, `读取草稿第 ${pageNo} 页`);
      const page = response.data && response.data.page;
      if (!page || !Array.isArray(page.rows)) throw new Error(`第 ${pageNo} 页响应缺少 data.page.rows`);

      pageCount = pageNo;
      const candidateTotal = Number(page.totalSize ?? page.total ?? page.totalCount ?? response.data.total);
      if (Number.isFinite(candidateTotal) && candidateTotal >= 0) {
        if (reportedTotal !== null && candidateTotal !== reportedTotal) {
          throw new Error('读取期间草稿总数发生变化，停止本次读取');
        }
        reportedTotal = candidateTotal;
      }

      const before = rowMap.size;
      for (const row of page.rows) {
        if (!row || row.id === undefined || row.id === null || row.id === '') {
          throw new Error(`第 ${pageNo} 页存在缺少产品 ID 的草稿，已安全停止`);
        }
        rowMap.set(String(row.id), row);
      }
      const added = rowMap.size - before;

      const totalPage = Number(page.totalPage);
      if (Number.isFinite(totalPage) && pageNo >= totalPage) break;
      if (page.rows.length < CONFIG.pageSize) break;
      if (added === 0) throw new Error(`第 ${pageNo} 页没有新增产品，服务端可能忽略 pageNo；已安全停止`);
      if (pageNo === CONFIG.maxPages) throw new Error(`草稿达到 ${CONFIG.maxPages} 页安全上限，未继续写入`);
    }

    const rows = [...rowMap.values()];
    if (reportedTotal !== null && rows.length !== reportedTotal) {
      throw new Error(`分页数量不一致：读取 ${rows.length}，服务端报告 ${reportedTotal}`);
    }
    return { rows, pageCount, reportedTotal };
  }

  async function fetchCategoryMap(rows) {
    const categoryMap = new Map();
    for (const batch of chunks(rows, CONFIG.categoryChunkSize)) {
      const response = await postForm('aggregationCat.json', {
        ids: batch.map((row) => row.id).join(','),
        site: CONFIG.site
      });
      assertApiSuccess(response, '读取泰国站分类映射');
      const groups = response.data;
      if (!groups || typeof groups !== 'object' || Array.isArray(groups)) {
        throw new Error('分类映射响应结构异常');
      }
      for (const [categoryId, group] of Object.entries(groups)) {
        // “无分类”、null、0 等分组不是可写入的分类 ID。
        if (!/^[1-9]\d*$/.test(categoryId)) continue;
        for (const productId of (group && group.idList) || []) {
          categoryMap.set(String(productId), String(categoryId));
        }
      }
    }
    return categoryMap;
  }

  async function fetchLogisticsByShop(shopIds) {
    const result = {};
    for (const batch of chunks(shopIds, CONFIG.shopChunkSize)) {
      const response = await postForm('getLogisticsByShops.json', { shopIds: batch.join(',') });
      assertApiSuccess(response, '读取店铺物流渠道');
      if (!response.data || typeof response.data !== 'object' || Array.isArray(response.data)) {
        throw new Error('店铺物流响应结构异常');
      }
      Object.assign(result, response.data);
    }
    return result;
  }

  function channelId(channel) {
    const id = Number(channel && (
      channel.logisticId ?? channel.logistic_id ?? channel.maskChannelId ?? channel.mask_channel_id
    ));
    return Number.isFinite(id) ? id : null;
  }

  function channelName(channel) {
    const name = channel && (channel.logistic_name || channel.logisticName || channel.name || channel.channelName);
    return typeof name === 'string' && name.trim() ? name.trim() : undefined;
  }

  function buildLogisticsPayload(channels) {
    if (!Array.isArray(channels)) return { error: '未返回物流渠道数组' };
    const available = new Map();
    for (const channel of channels) {
      const id = channelId(channel);
      if (id !== null) available.set(id, channel);
    }
    const targetChannelIds = TARGET_CHANNEL_IDS.filter((id) => available.has(id));
    if (!targetChannelIds.length) return { error: 'Standard Delivery（7000）和 Bulky（7001）均不可用' };

    const payload = [];
    for (const id of MANAGED_CHANNEL_IDS) {
      const source = available.get(id);
      if (!source) continue;
      const desired = CHANNELS[id];
      const enabled = targetChannelIds.includes(id) ? true : desired.enabled;
      const item = { logistic_id: id, enabled };
      const name = channelName(source) || desired.fallbackName;
      if (name) item.logistic_name = name;
      if (desired.is_free !== undefined) item.is_free = desired.is_free;
      payload.push(item);
    }
    return { payload, targetChannelIds };
  }

  function buildPlan(rows, categoryMap, logisticsByShop) {
    const fatalIssues = [];
    const byShop = new Map();

    for (const row of rows) {
      if (row.shopId === undefined || row.shopId === null || row.shopId === '') {
        fatalIssues.push({ type: 'missing_shop_id', productId: row.id });
        continue;
      }
      if (row.site && row.site !== CONFIG.site) {
        fatalIssues.push({ type: 'wrong_site', productId: row.id, shopId: row.shopId, site: row.site });
        continue;
      }
      if (!categoryMap.has(String(row.id))) {
        fatalIssues.push({ type: 'missing_category', productId: row.id, sku: row.itemSku, shopId: row.shopId });
        continue;
      }
      const key = String(row.shopId);
      if (!byShop.has(key)) byShop.set(key, { shopId: row.shopId, shopName: row.shopName, productIds: [] });
      byShop.get(key).productIds.push(row.id);
    }

    const shops = [];
    for (const [key, shop] of byShop.entries()) {
      const logisticsPlan = buildLogisticsPayload(logisticsByShop[key]);
      if (logisticsPlan.error) {
        fatalIssues.push({ type: 'logistics_preflight', shopId: shop.shopId, shopName: shop.shopName, reason: logisticsPlan.error });
      }
      shops.push({
        ...shop,
        logistics: logisticsPlan.payload || null,
        targetChannelIds: logisticsPlan.targetChannelIds || [],
        preflightError: logisticsPlan.error || null
      });
    }
    return { shops, fatalIssues };
  }

  function scanVisibleRequiredAttributes() {
    if (typeof document === 'undefined') {
      return { status: 'not_scanned', reason: '当前环境没有 DOM' };
    }
    const isVisible = (node) => {
      const style = window.getComputedStyle(node);
      return style.display !== 'none' && !['hidden', 'collapse'].includes(style.visibility) && node.getClientRects().length > 0;
    };
    const wrappers = [...document.querySelectorAll('.edit_attribute')];
    const wrapper = wrappers.find(isVisible);
    if (!wrapper) {
      return { status: 'not_scanned', reason: '当前没有可见的“编辑属性”弹窗' };
    }

    const categoryNode = [...wrapper.querySelectorAll('dt [title], dt .title, dt')].find(isVisible);
    const category = categoryNode ? (categoryNode.getAttribute('title') || categoryNode.textContent || '').trim() : '';
    const requiredAttributes = [...new Set([...wrapper.querySelectorAll('.page_edit_item .title.must')]
      .filter(isVisible)
      .map((node) => (node.textContent || '').replace(/\*/g, '').trim())
      .filter(Boolean))];
    const otherRequiredAttributes = requiredAttributes.filter((name) => !/^(品牌|brand)$/i.test(name));
    if (!requiredAttributes.length) return { status: 'not_scanned', category, reason: '没有可见红星字段，展开目标分类后确认；不能把空结果视为通过' };
    return { status: 'scanned', category, requiredAttributes, otherRequiredAttributes };
  }

  function isBusyResponse(response) {
    if (responseCode(response) !== -1) return false;
    const message = responseMessage(response);
    return /(任务.*(正在)?执行|执行中|processing|already\s+running|task.*running)/i.test(message);
  }

  // 仅保存本标签页本批次的范围、预检及进度，不备份商品详情。
  function readState() {
    const value = sessionStorage.getItem(STATE_KEY);
    if (!value) return null;
    const state = JSON.parse(value);
    // 兼容上一版进度，保留成功项和未知请求，不能通过升级抹掉进度。
    if (!['2.0.0', VERSION].includes(state.version)) throw new Error('进度版本不兼容，先核实旧任务状态');
    state.version = VERSION;
    return state;
  }

  function saveState(state) {
    state.updatedAt = new Date().toISOString();
    sessionStorage.setItem(STATE_KEY, JSON.stringify(state));
  }

  function hasUnresolved(state) {
    return Object.values(state.brands).some((s) => ['inflight', 'unknown'].includes(s.status)) ||
      Object.values(state.shopProgress).some((s) => ['inflight', 'unknown', 'accepted', 'awaiting_verification'].includes(s.status));
  }

  function selectRows(rows, scope) {
    return rows.filter((row) => (!scope.shopIds || scope.shopIds.includes(String(row.shopId))) &&
      (!scope.productIds || scope.productIds.includes(String(row.id))));
  }

  const scopeSignature = (rows) => JSON.stringify(rows.map((row) => [String(row.id), String(row.shopId), row.itemSku || '', row.site || '']).sort((a, b) => a[0].localeCompare(b[0])));

  function publicState(state, extra = {}) {
    const plan = buildPlan(state.rows, new Map(state.categories), state.logisticsByShop);
    return {
      version: VERSION, batchId: state.batchId, site: CONFIG.site,
      total: state.rows.length, updatedAt: state.updatedAt,
      readyForApply: plan.shops.some((shop) => !shop.preflightError),
      fatalIssues: plan.fatalIssues,
      categoriesToCheck: [...new Set(state.categories.map(([, cat]) => cat))].filter((cat) => !state.checkedCategoryIds.includes(cat)),
      shops: plan.shops.map((shop) => ({
        shopId: shop.shopId, shopName: shop.shopName, productCount: shop.productIds.length,
        targetChannelIds: shop.targetChannelIds, preflightError: shop.preflightError,
        progress: state.shopProgress[String(shop.shopId)] || { status: 'pending' }
      })),
      brand: {
        completed: Object.values(state.brands).filter((s) => s.status === 'ok').length,
        issues: Object.entries(state.brands).filter(([, s]) => s.status !== 'ok').map(([productId, s]) => ({ productId, ...s }))
      },
      verification: {
        status: plan.shops.length && !plan.fatalIssues.length && plan.shops.every((s) => state.shopProgress[String(s.shopId)]?.status === 'verified_sample') ? 'passed_sampled' : 'not_read_back',
        submittedShops: plan.shops.filter((s) => ['accepted', 'awaiting_verification', 'verified_sample'].includes(state.shopProgress[String(s.shopId)]?.status)).length,
        sampledShops: plan.shops.filter((s) => state.shopProgress[String(s.shopId)]?.status === 'verified_sample').length,
        note: '所有可处理商品写入结束后集中抽查；已受理不等于已验证'
      },
      ...extra
    };
  }

  async function getProduct(row) {
    const response = await getJson(`draft/edit/${row.id}.json`);
    assertApiSuccess(response, `读取 ${row.id}`);
    const p = response.data && response.data.product;
    if (!p || String(p.id) !== String(row.id) || String(p.shopId) !== String(row.shopId) || p.status !== 'draft') {
      throw new Error(`产品 ${row.id} 的 ID、店铺或草稿状态不匹配，未继续写入`);
    }
    return p;
  }

  async function applyBrands(rows, categoryMap, state) {
    for (const row of rows) {
      const id = String(row.id);
      const previous = state.brands[id];
      if (previous && previous.status === 'ok') continue;
      if (previous && ['inflight', 'unknown'].includes(previous.status)) {
        // 超时可能已写成功；仅核实这一个产品，不自动重发未知请求。
        try {
          const p = await getProduct(row);
          if (p.productExtra && p.productExtra.brand === 'NoBrand') {
            state.brands[id] = { status: 'ok', evidence: 'reconciled_readback' };
            saveState(state);
            continue;
          }
          state.brands[id] = { status: 'unknown', reason: '尚未确认旧请求结束，不自动重发' };
        } catch (error) {
          state.brands[id] = { status: 'unknown', reason: safeError(error) };
        }
        saveState(state);
        return false;
      }
      // 只用当前列表已经提供的确切品牌值跳过；不为“跳过”逐个读取详情。
      if (row.productExtra && row.productExtra.brand === 'NoBrand') {
        state.brands[id] = { status: 'ok', evidence: 'live_list' };
        saveState(state);
        continue;
      }
      state.brands[id] = { status: 'inflight' };
      saveState(state); // 必须先持久化再发送；刷新/中断后不会丢失未知请求。
      try {
        const editVos = JSON.stringify({
          categoryId: categoryMap.get(id), brand: 'NoBrand', hasCategory: true,
          attributes: null, id: row.id
        });
        const response = await postForm('draft/attribute/saveOrUpdate.json', { editVos });
        state.brands[id] = responseCode(response) === 0
          ? { status: 'ok', evidence: 'request_success' }
          : { status: 'fail', response };
      } catch (error) {
        state.brands[id] = { status: 'unknown', reason: safeError(error) };
      }
      saveState(state);
      if (state.brands[id].status !== 'ok') return false;
    }
    return true;
  }

  async function applyShopLogistics(shop, state) {
    let lastResponse = null;
    for (let attempt = 1; attempt <= CONFIG.logisticsMaxAttempts; attempt++) {
      state.shopProgress[String(shop.shopId)] = { status: 'inflight', attempt };
      saveState(state);
      try {
        const response = await postJson('draft/batch/updateProductLogistics.json', {
          platform: 'shopee',
          operateType: 0,
          editShopLogisticDtos: [{
            shopId: shop.shopId,
            productIds: shop.productIds,
            logistics: JSON.stringify(shop.logistics)
          }]
        });
        lastResponse = response;
        if (responseCode(response) === 0) {
          return { shopId: shop.shopId, shopName: shop.shopName, status: 'accepted', attempt, response };
        }
        if (!isBusyResponse(response)) {
          return { shopId: shop.shopId, shopName: shop.shopName, status: 'fail', attempt, response };
        }
        state.shopProgress[String(shop.shopId)] = { status: 'busy', attempt };
        saveState(state);
        if (attempt < CONFIG.logisticsMaxAttempts) await sleep(CONFIG.logisticsBusyWaitMs);
      } catch (error) {
        return { shopId: shop.shopId, shopName: shop.shopName, status: 'unknown', attempt, error: safeError(error) };
      }
    }
    return {
      shopId: shop.shopId,
      shopName: shop.shopName,
      status: 'busy_timeout',
      attempt: CONFIG.logisticsMaxAttempts,
      response: lastResponse
    };
  }

  function logisticsMatches(actual, desired) {
    if (typeof actual === 'string') {
      try { actual = JSON.parse(actual); } catch (_) { return false; }
    }
    if (!Array.isArray(actual)) return false;
    const normalizedBoolean = (value) => {
      if ([true, 1, '1', 'true'].includes(value)) return true;
      if ([false, 0, '0', 'false'].includes(value)) return false;
      return null;
    };
    return desired.every((target) => {
      const channel = actual.find((item) => channelId(item) === target.logistic_id);
      return channel && normalizedBoolean(channel.enabled) === target.enabled &&
        (target.is_free === undefined || (channel.is_free !== undefined && channel.is_free !== null && channel.is_free !== '' && Number(channel.is_free) === target.is_free));
    });
  }

  async function verifyShop(shop, row, state) {
    const key = String(shop.shopId);
    const previous = state.shopProgress[key];
    const outcomeUnknown = previous && (previous.outcomeUnknown || ['inflight', 'unknown'].includes(previous.status) || ['inflight', 'unknown'].includes(previous.submission));
    try {
      const p = await getProduct(row);
      const brand = !!p.productExtra && p.productExtra.brand === 'NoBrand';
      const logistics = !!p.productText && logisticsMatches(p.productText.logistics, shop.logistics);
      state.shopProgress[key] = {
        status: brand && logistics ? 'verified_sample' : 'awaiting_verification',
        sampleProductId: row.id, brand, logistics,
        actualBrand: p.productExtra && p.productExtra.brand,
        actualLogistics: p.productText && p.productText.logistics,
        submission: previous && previous.status,
        outcomeUnknown: !!outcomeUnknown && !(brand && logistics),
        note: brand && logistics ? '每店一个样本，不代表全量回读' : '仅回读；未确认任务完成或存在不一致，不重发物流'
      };
    } catch (error) {
      state.shopProgress[key] = { status: 'awaiting_verification', outcomeUnknown: !!outcomeUnknown, sampleProductId: row.id, error: safeError(error), note: 'not_read_back；下次仅重试抽查' };
    }
    saveState(state);
    return state.shopProgress[key].status === 'verified_sample';
  }

  async function run(options = {}) {
    assertPageContext();
    const apply = options.apply === true;
    if (window[LOCK_KEY]) throw new Error(`已有批量任务正在运行: ${JSON.stringify(window[LOCK_KEY])}`);
    const runId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    window[LOCK_KEY] = { runId, apply, startedAt: new Date().toISOString() };

    try {
      let state = readState();
      if (!apply) {
        if (state && options.newBatch !== true) {
          for (const key of ['shopIds', 'productIds']) {
            if (options[key] !== undefined && (!Array.isArray(options[key]) ||
              JSON.stringify([...new Set(options[key].map(String))].sort()) !== JSON.stringify((state.scope[key] || []).slice().sort()))) {
              throw new Error('预检范围与缓存批次不同，请传 newBatch:true；不会忽略新范围而返回旧批次');
            }
          }
          return publicState(state, { mode: 'preview_cached', note: '缓存进度；执行/续跑时再核对实时范围和分类' });
        }
        if (state && hasUnresolved(state)) throw new Error('旧批次有未确认请求，先用原 batchId 只读核实，不可清空进度重跑');
        // 重建预检保留原范围；省略筛选不能默默扩大到全部店铺。
        const scope = state ? JSON.parse(JSON.stringify(state.scope)) : {};
        for (const key of ['shopIds', 'productIds']) {
          if (options[key] !== undefined) {
            if (!Array.isArray(options[key]) || !options[key].length) throw new Error(`${key} 必须为非空数组`);
            scope[key] = [...new Set(options[key].map(String))];
          }
        }
        const { rows: allRows } = await fetchAllDrafts();
        const rows = selectRows(allRows, scope);
        const categoryMap = await fetchCategoryMap(rows);
        const shopIds = [...new Set(rows.filter((r) => r.shopId != null && r.shopId !== '').map((r) => String(r.shopId)))];
        state = {
          version: VERSION, batchId: runId, scope,
          rows: rows.map(({ id, shopId, shopName, itemSku, site }) => ({ id, shopId, shopName, itemSku, site })),
          categories: [...categoryMap], logisticsByShop: await fetchLogisticsByShop(shopIds),
          logisticsCheckedAt: Date.now(), checkedCategoryIds: [], brands: {}, shopProgress: {}
        };
        saveState(state);
        return publicState(state, { mode: 'preview', requiredAttributeCheck: scanVisibleRequiredAttributes() });
      }
      if (!state || options.batchId !== state.batchId) throw new Error('先预检，再使用返回的 batchId 执行/续跑；不能套用旧的全局必填属性标志');
      if (options.newBatch || options.shopIds !== undefined || options.productIds !== undefined) throw new Error('应用时范围固定；变更范围请先预检新批次');

      // 每次提交/续跑只核对列表身份与分类，不全量读取商品详情。
      const { rows: allRows } = await fetchAllDrafts();
      const rows = selectRows(allRows, state.scope);
      if (scopeSignature(rows) !== scopeSignature(state.rows)) return publicState(state, { state: 'scope_changed', note: '草稿 ID、SKU、店铺或站点范围变化；未写入。先核实变更，再预检新批次。' });
      const categoryMap = await fetchCategoryMap(rows);
      const oldCategories = new Map(state.categories);
      const changed = rows.filter((r) => categoryMap.get(String(r.id)) !== oldCategories.get(String(r.id)));
      if (changed.length) {
        if (hasUnresolved(state)) return publicState(state, { state: 'context_changed_with_pending_request', note: '分类变化且存在未确认任务，先在页面核实任务；未写入' });
        for (const row of changed) {
          delete state.brands[String(row.id)];
          delete state.shopProgress[String(row.shopId)];
          const category = categoryMap.get(String(row.id));
          state.checkedCategoryIds = state.checkedCategoryIds.filter((id) => id !== category);
        }
        state.categories = [...categoryMap];
        saveState(state);
        return publicState(state, { state: 'category_changed', changedProductIds: changed.map((r) => r.id), note: '只补查变化分类的当前必填项，再用原 batchId 续跑' });
      }
      if (options.checkedCategoryIds !== undefined) {
        if (!Array.isArray(options.checkedCategoryIds)) throw new Error('checkedCategoryIds 必须为实际已检查并报告的分类 ID 数组');
        const valid = new Set([...categoryMap.values()]);
        if (options.checkedCategoryIds.some((id) => !valid.has(String(id)))) throw new Error('检查记录包含本批次之外的分类');
        state.checkedCategoryIds = [...new Set([...state.checkedCategoryIds, ...options.checkedCategoryIds.map(String)])];
      }
      if (Date.now() - state.logisticsCheckedAt > CONFIG.logisticsCacheMs && !hasUnresolved(state)) {
        const shopIds = [...new Set(rows.filter((r) => r.shopId != null && r.shopId !== '').map((r) => String(r.shopId)))];
        const refreshed = await fetchLogisticsByShop(shopIds);
        for (const id of shopIds) {
          if (JSON.stringify(buildLogisticsPayload(refreshed[id])) !== JSON.stringify(buildLogisticsPayload(state.logisticsByShop[id]))) delete state.shopProgress[id];
        }
        state.logisticsByShop = refreshed;
        state.logisticsCheckedAt = Date.now();
      }
      saveState(state);
      const plan = buildPlan(rows, categoryMap, state.logisticsByShop);
      const byId = new Map(rows.map((row) => [String(row.id), row]));
      const blocked = [];
      let processedShops = 0;
      const maxShops = options.maxShops === undefined ? Infinity : Number(options.maxShops);
      if (!(maxShops >= 1) || (!Number.isInteger(maxShops) && maxShops !== Infinity)) throw new Error('maxShops 必须为正整数');
      for (const shop of plan.shops) {
        const key = String(shop.shopId);
        const previous = state.shopProgress[key];
        if (previous && (previous.status === 'verified_sample' || (['accepted', 'awaiting_verification'].includes(previous.status) && !previous.outcomeUnknown && !['inflight', 'unknown'].includes(previous.submission)))) continue;
        const shopRows = shop.productIds.map((id) => byId.get(String(id)));
        if (previous && (['inflight', 'unknown'].includes(previous.status) || previous.outcomeUnknown || ['inflight', 'unknown'].includes(previous.submission))) {
          // 仅未知请求例外：继续任何写入前先核实，不能因延后常规检查而盲目重发。
          if (!await verifyShop(shop, shopRows[0], state)) return publicState(state, { state: 'awaiting_verification', blocked });
          // 已核实旧请求，不占用本次新增提交的店铺额度。
          continue;
        } else {
          const unchecked = [...new Set(shopRows.map((r) => categoryMap.get(String(r.id))))].filter((cat) => !state.checkedCategoryIds.includes(cat));
          if (shop.preflightError || unchecked.length) {
            blocked.push({ shopId: shop.shopId, reason: shop.preflightError || 'required_attributes_not_checked', categoryIds: unchecked });
            continue;
          }
          console.log(`正在处理 ${shop.shopName || key}：品牌 → 物流；全部写入后统一检查`);
          if (!await applyBrands(shopRows, categoryMap, state)) return publicState(state, { state: 'brand_stopped', blocked });
          const alreadyCorrect = shopRows.every((r) => r.productText && logisticsMatches(r.productText.logistics, shop.logistics));
          state.shopProgress[key] = alreadyCorrect
            ? { status: 'accepted', evidence: 'all_live_list_values_match' }
            : await applyShopLogistics(shop, state);
          saveState(state);
          if (state.shopProgress[key].status !== 'accepted') return publicState(state, { state: 'logistics_stopped', blocked });
        }
        processedShops++;
        if (processedShops >= maxShops) break;
      }
      const submittedStatuses = ['accepted', 'awaiting_verification', 'verified_sample'];
      const remaining = plan.shops.filter((s) => !s.preflightError && !blocked.some((b) => String(b.shopId) === String(s.shopId)) && !submittedStatuses.includes(state.shopProgress[String(s.shopId)]?.status));
      if (remaining.length) return publicState(state, { state: 'partial', blocked, processedShops, verificationDeferred: true, remainingShopIds: remaining.map((s) => s.shopId) });

      const toVerify = plan.shops.filter((s) => ['accepted', 'awaiting_verification'].includes(state.shopProgress[String(s.shopId)]?.status));
      if (toVerify.length) {
        // 统一收尾：一次轻量范围/分类对账，发现替换、新增、消失时不冒报全批完成。
        const finalRows = selectRows((await fetchAllDrafts()).rows, state.scope);
        if (scopeSignature(finalRows) !== scopeSignature(state.rows)) return publicState(state, { state: 'scope_changed', blocked, processedShops, note: '写入阶段后发现范围变化；保留已提交记录，未自动处理新增商品，未完成统一验证' });
        const finalCategories = await fetchCategoryMap(finalRows);
        const changedIds = finalRows.filter((r) => finalCategories.get(String(r.id)) !== categoryMap.get(String(r.id))).map((r) => r.id);
        if (changedIds.length) return publicState(state, { state: 'context_changed_with_pending_request', changedProductIds: changedIds, note: '写入后分类变化；保留提交记录，先核实，不重发任务' });
        console.log('所有可处理店铺已提交，开始统一抽查');
        for (const shop of toVerify) {
          await verifyShop(shop, byId.get(String(shop.productIds[0])), state);
          // 普通值不一致集中列出；读取异常（包括限流）则停读，续跑只查未通过项。
          if (state.shopProgress[String(shop.shopId)].error) break;
        }
      }
      const complete = plan.shops.every((s) => state.shopProgress[String(s.shopId)]?.status === 'verified_sample');
      const pendingVerification = plan.shops.some((s) => ['accepted', 'awaiting_verification'].includes(state.shopProgress[String(s.shopId)]?.status));
      return publicState(state, {
        state: pendingVerification ? 'awaiting_verification' : complete && !plan.fatalIssues.length && !blocked.length ? 'complete_sampled' : 'partial',
        blocked, processedShops,
        verification: {
          status: pendingVerification ? 'pending' : complete && !plan.fatalIssues.length && !blocked.length ? 'passed_sampled' : 'partial',
          sampledShops: plan.shops.filter((s) => state.shopProgress[String(s.shopId)]?.status === 'verified_sample').length,
          note: '集中检查，每店一个样本；不代表全量商品详情回读'
        }
      });
    } finally {
      delete window[LOCK_KEY];
    }
  }

  window.runBigSellerShopeeBatch = run;
  window.scanBigSellerRequiredAttributes = scanVisibleRequiredAttributes;
  window.getBigSellerShopeeBatchProgress = () => {
    const state = readState();
    return state ? publicState(state) : { state: 'no_batch' };
  };
  console.info(`BigSeller Shopee batch v${VERSION} 已加载。先运行 await window.runBigSellerShopeeBatch({apply:false})`);
})();
