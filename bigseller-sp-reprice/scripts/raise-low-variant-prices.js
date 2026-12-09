function originalAtMost70(original,promotion){
  if(!Number.isFinite(original)||!Number.isFinite(promotion)||original<=0||promotion<=0)throw Error('Invalid price');
  return promotion*10<=original*7?original:Math.ceil(promotion*10/7);
}
function planRaiseOnly(variants,fixedSkus){
  const sale=v=>Number(v.salePrice||v.originalPrice);
  const maxPromotion=Math.max(...variants.map(sale));
  const maxOriginal=Math.max(...variants.map(v=>Number(v.originalPrice)));
  const minimumPromotion=Math.ceil(maxPromotion/5),minimumOriginal=Math.ceil(maxOriginal/5);
  if(variants.some(v=>fixedSkus.has(v.sku)&&(sale(v)<minimumPromotion||Number(v.originalPrice)<minimumOriginal)))throw Error('Fixed table target prevents separate price ratios<=5');
  const changes=[];
  const result=variants.map(v=>{
    if(fixedSkus.has(v.sku)||(sale(v)>=minimumPromotion&&Number(v.originalPrice)>=minimumOriginal))return {...v};
    const promotion=Math.max(sale(v),minimumPromotion);
    // Seven tenths is a cap, not a required exact discount. Preserve originals
    // already at/below the cap; increase originals only when the ratio is higher.
    const original=originalAtMost70(Number(v.originalPrice),promotion);
    const next={...v,originalPrice:original,salePrice:promotion};
    for(const field of ['originalPrice','salePrice'])if(next[field]!==v[field])changes.push({id:v.id,sku:v.sku,field,old:v[field],new:next[field]});
    return next;
  });
  const promotions=result.map(sale),originals=result.map(v=>Number(v.originalPrice));
  if(promotions.some(v=>!Number.isFinite(v)||v<=0)||originals.some(v=>!Number.isFinite(v)||v<=0))throw Error('Invalid price');
  const promotionRatioAfter=Math.max(...promotions)/Math.min(...promotions),originalRatioAfter=Math.max(...originals)/Math.min(...originals);
  if(promotionRatioAfter>5+1e-9||originalRatioAfter>5+1e-9)throw Error('Separate price ratio still exceeds5');
  return {maxPromotion,minimumPromotion,promotionRatioAfter,originalRatioAfter,changes,variants:result};
}

function startRatioLiftReprice(table,authorizedTargets=[],completedKeys=[],knownFullActivities=[],options={}) {
  if(options.raiseNonTargetOnly!==true)throw Error('Explicit raise-only authorization required');
  if(options.allowInventoryPassthrough!==true)throw Error('Inventory passthrough is not authorized. This runner requires another verified price-only transport before use.');
  if(window.__repriceBatch)throw Error('Existing queue: inspect before resuming');
  const q=window.__repriceBatch={cursor:0,phase:'prepare',done:false,stop:false,leaseUntil:Date.now()+45000,lastRequest:0,interval:1000,records:[],pendingBackup:null,backupAck:null,events:[]};
  q.concurrency=Math.max(1,Math.min(4,Number(options.concurrency)||2));
  q.deferVerification=options.deferVerification===true;
  if(options.requestIntervalMs===500)q.interval=500;
  const active=()=>!q.stop&&Date.now()<q.leaseUntil;
  const completed=new Set(completedKeys);
  const fullActivities=new Set(knownFullActivities);
  const note=(type,data)=>q.events.push({time:new Date().toISOString(),type,...data});
  async function request(path,options={}){
    if(!active())throw Error('Stopped or lease expired');
    const slot=Math.max(Date.now(),q.nextRequestAt||0,q.cooldownUntil||0);q.nextRequestAt=slot+q.interval;const delay=slot-Date.now();
    if(delay)await new Promise(r=>setTimeout(r,delay));
    if(!active())throw Error('Stopped or lease expired');
    q.lastRequest=Date.now();
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
    try{
      const r=await fetch('/api'+path,{credentials:'same-origin',cache:'no-store',...options,signal:controller.signal});
      const j=await r.json();
      if(r.status===429||/E0901|too frequent|rate limit|操作频繁|请求频繁/i.test(JSON.stringify(j))){q.interval=2000;q.concurrency=Math.min(q.concurrency,2);q.cooldownUntil=Date.now()+30000;await new Promise(r=>setTimeout(r,30000));}
      return {http:r.status,ok:r.ok,body:j};
    }finally{clearTimeout(timer)}
  }
  const postJson=(p,b)=>request(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});
  const postForm=(p,b)=>request(p,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(b).toString()});
  function must(r){if(!r.ok||r.body.code!==0)throw Error(JSON.stringify(r));return r.body.data;}
  async function detail(p){
    const outer=must(await request('/v1/product/listing/shopee/getDiscountPriceInfoById.json?id='+p.id+'&shopId='+p.shopId));
    const d=outer?.data;
    if(outer.code!==0||!d||d.id!==p.id||d.shopId!==p.shopId||d.currency!=='THB')throw Error('Discount identity/schema mismatch');
    return d;
  }
  function backup(d){return {discountId:d.discountId,purchaseLimit:d.purchaseLimit,hasVariation:d.hasVariation,activities:d.activityEditVoList,variants:(d.variationDiscountVoList||[]).map(v=>({id:v.id,skuId:v.skuId,sku:v.variationSku,originalPrice:v.price,salePrice:v.salePrice}))};}
  async function syncProduct(p,reason){
    const r=await request('/v1/product/listing/shopee/syncProductById.json?id='+p.id);
    p.syncAttempts=p.syncAttempts||[];p.syncAttempts.push({reason,http:r.http,code:r.body.code,message:r.body.msg,success:r.body.data===true,time:new Date().toISOString()});
    if(!r.ok||r.body.code!==0||r.body.data!==true)throw Error('Product sync failed: '+JSON.stringify(p.syncAttempts.at(-1)));
  }
  function expected(p){return (p.preservationVariants||p.before.variants).map(v=>{const t=p.targets.find(t=>t.sku===v.sku);return {...v,originalPrice:t?t.originalPrice:v.originalPrice,salePrice:t?t.salePrice:v.salePrice};});}
  function matches(p,d){return !!d.discountId&&!!d.activities?.some(a=>a.discountId===d.discountId&&a.activityStatus==='ongoing')&&d.variants.length===p.expected.length&&p.expected.every(e=>d.variants.some(v=>v.id===e.id&&v.sku===e.sku&&Number(v.originalPrice)===Number(e.originalPrice)&&Number(v.salePrice||v.originalPrice)===Number(e.salePrice||e.originalPrice)));}
  async function directPromotion(p){
    const a=p.before.activities?.find(a=>a.activityStatus==='ongoing'&&a.discountId===p.before.discountId&&a.shopId===p.shopId);
    if(!a||!p.before.variants.every(v=>Number(v.originalPrice)===Number(p.expected.find(e=>e.id===v.id).originalPrice)))return;
    p.status='processing';q.phase='promotion';p.originalStatus='equal';
    const payload={id:p.id,shopId:p.shopId,hasVariation:p.before.hasVariation?1:0,discountId:a.discountId,purchaseLimit:p.before.purchaseLimit??0,salePrice:null,operate:'edit',variationDiscountVoList:p.expected.map(v=>({id:v.id,salePrice:v.salePrice==null||v.salePrice===''||Number(v.salePrice)===Number(v.originalPrice)?'':v.salePrice}))};
    const attempt={activity:a.discountName,discountId:a.discountId,status:'submitting',payload};p.directAttempt=attempt;
    try{
      const r=await postForm('/v1/product/listing/shopee/saveDiscountPriceInfo.json',{editVos:JSON.stringify(payload)});attempt.response=r;
      if(r.ok&&r.body.code===0&&r.body.data===true){attempt.status='accepted';p.promotionStatus='accepted_pending_readback';p.verificationExpected=p.expected;p.discountId=a.discountId;p.status='submitted';p.retryOutcome='promotion_saved_in_existing_activity';return;}
      attempt.status='rejected';await syncProduct(p,'after_direct_promotion_error');p.afterDirectError=backup(await detail(p));
      if(matches(p,p.afterDirectError)){p.after=p.afterDirectError;p.status='verified';p.originalStatus='equal';p.promotionStatus='previously_verified';p.verification='matched';p.retryOutcome='matched_after_error_sync';return;}
      p.status='prepared';
    }catch(e){p.promotionError=String(e);p.promotionStatus='unknown';p.status='unknown';}
  }
  async function original(p,input){
    // Inventory is transient request data only. User explicitly authorized sending
    // fresh unchanged values on 2026-09-17. Never store it in q or any event.
    const d=must(await request('/v1/product/listing/shopee/getProductStockAndPrice.json?id='+p.id));
    if(d.id!==p.id||!Array.isArray(d.data))throw Error('Original price schema mismatch');
    const before=p.before.variants,vs=d.data;
    if(vs.length!==before.length||vs.some(v=>!before.some(b=>String(b.skuId)===String(v.skuId)&&b.sku===v.sku)))throw Error('Variant identity changed');
    if(p.targets.some(t=>vs.filter(v=>v.sku===t.sku).length!==1))throw Error('Exact SKU match missing or ambiguous');
    p.expected=expected(p);
    if(vs.every(v=>Number(v.price)===Number(p.expected.find(b=>String(b.skuId)===String(v.skuId)).originalPrice))){
      if(p.resumedFromCheckpoint&&before.some(b=>Number(b.originalPrice)!==Number(p.expected.find(e=>e.id===b.id).originalPrice))){p.originalStatus='readback_after_partial_error';p.originalError='Current original prices match targets after interruption, but the previous save response is unavailable';}
      else p.originalStatus='equal';return;
    }
    // Preserve any concurrent non-target price edit instead of overwriting it.
    if(vs.some(v=>!p.targets.some(t=>t.sku===v.sku)&&Number(v.price)!==Number(before.find(b=>String(b.skuId)===String(v.skuId)).originalPrice)))throw Error('Non-target price changed after backup');
    if(vs.some(v=>v.stock==null||((v.multiLocationFlag||d.multiLocation)&&!v.stockInfoVos?.length)))throw Error('Cannot preserve current inventory structure');
    const payload=[{id:p.id,data:vs.map(v=>{const t=p.targets.find(t=>t.sku===v.sku);const o={variationId:v.variationId,price:p.expected.find(b=>String(b.skuId)===String(v.skuId)).originalPrice,stock:v.stock};if((v.multiLocationFlag||d.multiLocation)&&v.stockInfoVos?.length)o.stockInfoVos=v.stockInfoVos.map(s=>({locationId:s.locationId,stock:s.stock}));return o;})}];
    p.originalStatus='submitting';note('original_before_submit',{id:p.id,targets:p.targets});
    const r=await postForm('/v1/product/listing/shopee/modifyStockAndPrice.json',{stockData:JSON.stringify(payload)});
    p.originalResponse={http:r.http,code:r.body.code,message:r.body.msg,result:typeof r.body.data==='string'?r.body.data:null};
    if(!r.ok||r.body.code!==0){p.originalStatus='rejected';throw Error(JSON.stringify(p.originalResponse));}
    p.originalStatus='accepted';
  }
  async function promotion(p,input,restore=false){
    // Successful removal makes operate=add certain. Reuse the complete, durable
    // identity/activity backup instead of fetching the same product again.
    const d=p.removalDiscountConfirmed?{discountId:null,hasVariation:p.before.hasVariation,activityEditVoList:p.before.activities,variationDiscountVoList:p.before.variants.map(v=>({id:v.id,variationSku:v.sku}))}:await detail(p),variants=d.variationDiscountVoList||[],saved=p.before.variants;
    if(variants.length!==saved.length||variants.some(v=>!saved.some(b=>b.id===v.id&&b.sku===v.variationSku)))throw Error('Promotion variant identity changed');
    const desired=restore?(p.preservationVariants||saved):p.expected;
    p.attempts=p.attempts||[];
    const activities=d.activityEditVoList||[];
    for(let index=0;index<activities.length;index++){
      const a=activities[index];if(a.activityStatus!=='ongoing')continue;
      if(a.shopId!==p.shopId||!Number.isSafeInteger(a.discountId))throw Error('Activity identity mismatch');
      if(fullActivities.has(a.discountId)){p.attempts.push({index:index+1,discountId:a.discountId,activity:a.discountName,status:'skipped_known_full',reason:'This activity already returned its 1000 item capacity limit in this run'});continue;}
      const payload={id:p.id,shopId:p.shopId,hasVariation:d.hasVariation?1:0,discountId:a.discountId,purchaseLimit:p.before.purchaseLimit??0,salePrice:null,operate:d.discountId?'edit':'add',variationDiscountVoList:variants.map(v=>{const b=desired.find(b=>b.id===v.id);return {id:v.id,salePrice:b.salePrice==null||b.salePrice===''||Number(b.salePrice)===Number(b.originalPrice)?'':b.salePrice};})};
      const attempt={index:index+1,discountId:a.discountId,activity:a.discountName,payload,status:'submitting'};p.attempts.push(attempt);q.phase=restore?'restore':'promotion';
      const r=await postForm('/v1/product/listing/shopee/saveDiscountPriceInfo.json',{editVos:JSON.stringify(payload)});
      attempt.response=r;
      if(r.ok&&r.body.code===0&&r.body.data===true){attempt.status='accepted';p.discountId=a.discountId;p.promotionStatus=restore?'restored_pending_readback':'accepted_pending_readback';p.verificationExpected=desired;return;}
      const msg=JSON.stringify(r.body);attempt.status='rejected';
      if(r.ok&&r.body.code!==0&&/maximum of 1000 items/i.test(msg)){
        fullActivities.add(a.discountId);
        // A full promotion is a signal to try the next group. Refresh platform
        // state even if an earlier removal receipt was inconclusive.
        const sr=await request('/v1/product/listing/shopee/syncProductById.json?id='+p.id);
        attempt.fullActivitySync={http:sr.http,code:sr.body.code,success:sr.body.data===true,time:new Date().toISOString()};
        if(!sr.ok||sr.body.code!==0||sr.body.data!==true){p.promotionStatus='sync_failed';p.promotionError='Could not synchronize after full activity';return;}
        const refreshed=await detail(p);
        if((refreshed.variationDiscountVoList||[]).length!==saved.length||refreshed.variationDiscountVoList.some(v=>!saved.some(b=>b.id===v.id&&b.sku===v.variationSku)))throw Error('Identity changed after full activity sync');
        const emptyAfterSync=!refreshed.discountId&&refreshed.variationDiscountVoList.every(v=>v.salePrice==null||v.salePrice==='');
        attempt.emptyPromotionAfterSync=emptyAfterSync;
        if(emptyAfterSync){d.discountId=null;continue;}
        if(!p.removalDiscountConfirmed){p.promotionStatus='sync_state_conflict';p.promotionError='After synchronization an existing promotion remains; activity state requires reconciliation before switching';return;}
        // BigSeller persists salePrice even when Shopee rejects an add. Clear
        // those failed discount entries before adding to the next activity.
        const reset={...payload,operate:'edit',variationDiscountVoList:variants.map(v=>({id:v.id,salePrice:''}))};
        const cr=await postForm('/v1/product/listing/shopee/saveDiscountPriceInfo.json',{editVos:JSON.stringify(reset)});
        attempt.clearFailedEntry={payload:reset,response:cr};
        if(!cr.ok||(cr.body.code!==0&&!/discount_item_not_exist|item is not in this discount/i.test(JSON.stringify(cr.body)))){p.promotionStatus='clear_failed';return;}
        const cd=await detail(p);
        if(cd.discountId||(cd.variationDiscountVoList||[]).some(v=>v.salePrice!=null&&v.salePrice!=='')){p.promotionStatus='clear_not_confirmed';return;}
        continue;
      }
      if(r.ok&&r.body.code!==0&&/already in this discount/i.test(msg)){
        const retry={...payload,operate:'edit'};
        const er=await postForm('/v1/product/listing/shopee/saveDiscountPriceInfo.json',{editVos:JSON.stringify(retry)});
        attempt.editExistingRetry={payload:retry,response:er};
        if(er.ok&&er.body.code===0&&er.body.data===true){attempt.status='accepted_edit_existing';p.discountId=a.discountId;p.promotionStatus=restore?'restored_pending_readback':'accepted_pending_readback';p.verificationExpected=desired;return;}
      }
      if(r.ok&&r.body.code!==0&&/活动|discount|campaign|promotion|bundle|limit.*item|item.*limit/i.test(msg)&&!/E0901|频繁|rate limit/i.test(msg))continue;
      p.promotionStatus=r.ok&&r.body.code!==0?'rejected':'unknown';return;
    }
    p.promotionStatus='activities_exhausted';
  }
  async function pool(items,fn){
    let cursor=0;
    await Promise.all(Array.from({length:Math.min(q.concurrency,items.length)},async()=>{while(cursor<items.length){if(!active())throw Error('Stopped or lease expired');await fn(items[cursor++]);}}));
  }
  async function processSku(input){
    const rec=input.resumeRecord||{batchId:input.batchId,row:Math.min(...input.products.flatMap(p=>p.targets.map(t=>t.row))),sku:input.batchId,status:'prepare',products:[],remove:null};q.records.push(rec);q.phase='prepare';
    rec.runStartedAt=new Date().toISOString();
    if(input.resumeRecord){
      if(rec.batchId!==input.batchId||rec.status!=='removing'||rec.products.some(p=>p.status!=='prepared'||!p.before?.variants?.length||p.targets.some(t=>p.before.variants.filter(v=>v.sku===t.sku).length!==1)))throw Error('Unsupported resume checkpoint');
      rec.resumedAt=new Date().toISOString();for(const p of rec.products)p.resumedFromCheckpoint=true;
      if(options.checkResumePrices){
        await pool(rec.products,async p=>{
          try{
            p.recoveryReadback=backup(await detail(p));
            const desired=p.before.variants.map(b=>{const t=p.targets.find(t=>t.sku===b.sku);return {...b,originalPrice:t?t.originalPrice:b.originalPrice,salePrice:t?t.salePrice:b.salePrice};});
            const matched=p.recoveryReadback.discountId&&p.recoveryReadback.variants.length===desired.length&&desired.every(e=>p.recoveryReadback.variants.some(a=>a.id===e.id&&a.sku===e.sku&&Number(a.originalPrice)===Number(e.originalPrice)&&Number(a.salePrice||a.originalPrice)===Number(e.salePrice||e.originalPrice)));
            if(p.resumeUnknownPromotion||matched){p.resumeSkipWrite=true;p.promotionStatus='unknown';p.promotionError='Browser disconnected before a durable save receipt; recovered price readback '+(matched?'matches':'does not match')+' targets. Not resubmitted.';}
          }catch(e){p.resumeSkipWrite=true;p.promotionStatus='unknown';p.promotionError='Recovery read failed; not resubmitted: '+String(e);}
        });
      }
    }else{
    rec.products=input.products.map(p=>({...p,targets:p.targets.map(t=>({...t}))}));
    await pool(rec.products,async p=>{
      try{await syncProduct(p,'retry_previous_error');p.before=backup(await detail(p));p.backupAt=new Date().toISOString();
        if(authorizedTargets.length)p.targets=authorizedTargets.filter(t=>p.before.variants.some(v=>v.sku===t.sku)&&!completed.has(p.id+'|'+t.sku)).map(t=>({...t}));
        if(!p.targets.length){p.status='no_remaining_exact_targets';return;}
        if(p.targets.some(t=>p.before.variants.filter(v=>v.sku===t.sku).length!==1))throw Error('Missing or ambiguous target SKU');
        if(p.targets.some(t=>!(Number(t.originalPrice)>Number(t.salePrice)&&Number(t.salePrice)>0)))throw Error('Invalid target prices');
        p.preservationVariants=p.before.variants.map(v=>{const previous=p.referenceBefore?.variants.find(b=>b.id===v.id&&b.sku===v.sku);return {...v,salePrice:!p.targets.some(t=>t.sku===v.sku)&&(v.salePrice==null||v.salePrice==='')&&previous?previous.salePrice:v.salePrice};});
        p.expected=expected(p);
        const proposal=planRaiseOnly(p.expected,new Set(p.targets.map(t=>t.sku)));
        p.ratioAdjustment=proposal;
        p.preservationVariants=proposal.variants;
        p.expected=expected(p);
        if(matches(p,p.before)){p.status='verified';p.after=p.before;p.originalStatus='equal';p.promotionStatus='previously_verified';p.verification='matched';p.retryOutcome='already_matches_after_platform_sync';}
        else p.status='prepared';
      }catch(e){p.status='prepare_failed';p.error=String(e)}
    });
    }
    let ready=rec.products.filter(p=>p.status==='prepared');
    if(!ready.length){rec.status='complete';rec.runFinishedAt=new Date().toISOString();return;}
    q.pendingBackup=input.batchId;q.phase='awaiting_backup';
    while(q.backupAck!==input.batchId){if(!active())throw Error('Stopped waiting for durable backup');await new Promise(r=>setTimeout(r,250));}
    q.pendingBackup=null;
    await pool(ready,async p=>{await directPromotion(p)});
    ready=rec.products.filter(p=>p.status==='prepared');
    if(!ready.length){rec.status='submitted_pending_verification';rec.submitFinishedAt=new Date().toISOString();q.phase='checkpoint';return;}
    q.phase='remove';rec.status='removing';
    const rr=rec.remove?.submit||await postJson('/v1/product/information/batch/removeActivityInfo.json',{ids:ready.map(p=>p.id),platform:'shopee',activityTypes:[1,3]});rec.remove=rec.remove||{submit:rr};
    const key=must(rr);if(!key)throw Error('No removal progress key');
    if(input.resumeRemovalResult){
      const d=input.resumeRemovalResult;
      if(d.code!==1||d.num!==ready.length*2||d.totalNum!==ready.length*2||(d.data||[]).some(s=>!ready.some(p=>String(s).startsWith(String(p.itemId)+' '))))throw Error('Invalid completed removal receipt');
      rec.remove.progress={body:{code:0,data:d},source:'Completed checkProcess response observed before its progress key expired'};
    }else{
    for(let n=0;n<180;n++){
      const pr=await postForm('/v1/process/checkProcess.json',{key,type:'removeActivity'});rec.remove.progress=pr;
      const d=must(pr);if(d.code===1)break;if(d.code===-1||n===179)throw Error('Removal progress incomplete');
    }
    }
    const removalResult=rec.remove.progress.body.data;
    const failures=Array.isArray(removalResult.data)?removalResult.data:[];
    const attributable=removalResult.failNum===0||(failures.length===removalResult.failNum&&failures.every(x=>typeof x==='string'&&ready.some(p=>x.startsWith(String(p.itemId)+' '))));
    for(const p of ready)p.removalDiscountConfirmed=attributable&&!failures.some(x=>x.startsWith(String(p.itemId)+' ')&&x.includes('折扣活动'));
    for(const p of ready)if(p.removalDiscountConfirmed&&p.before.discountId)fullActivities.delete(p.before.discountId);
    await pool(ready,async p=>{
      if(p.resumeSkipWrite){p.status='unknown';return;}
      if(['verified','verified_with_original_warning','unknown'].includes(p.status)||p.promotionStatus==='accepted_pending_readback')return;
      q.phase='original';p.status='processing';
      try{await original(p,input);}catch(e){p.originalError=String(e);if(p.originalStatus==='submitting'){p.originalStatus='unknown';p.status='unknown';return;}p.originalStatus=p.originalStatus||'prepare_failed';
        // Multi-variant saves can partly succeed. Read prices before choosing the
        // promotion target; retain the original API error even if local prices match.
        let reached=false;
        try{const fresh=backup(await detail(p));p.afterOriginalFailure=fresh;reached=!!p.expected&&p.expected.every(b=>fresh.variants.some(v=>v.id===b.id&&Number(v.originalPrice)===Number(b.originalPrice)));}catch(e){p.partialCheckError=String(e)}
        if(reached)p.originalStatus='readback_after_partial_error';
        else {try{await promotion(p,input,true)}catch(e){p.restoreError=String(e)}p.status='original_failed';return;}}
      try{await promotion(p,input)}catch(e){p.promotionError=String(e);p.promotionStatus=/AbortError|Failed to fetch/.test(String(e))||p.attempts?.at(-1)?.status==='submitting'?'unknown':'failed';}
      p.status='submitted';
    });
    if(q.deferVerification){rec.status='submitted_pending_verification';rec.submitFinishedAt=new Date().toISOString();q.phase='checkpoint';return;}
    q.phase='verify';
    await pool(ready,async p=>{
      if(!p.verificationExpected)return;
      try{const d=await detail(p);p.after=backup(d);const expect=p.verificationExpected;
        const match=p.after.discountId===p.discountId&&p.after.variants.length===expect.length&&expect.every(e=>p.after.variants.some(a=>a.id===e.id&&a.sku===e.sku&&Number(a.originalPrice)===Number(e.originalPrice)&&Number(a.salePrice||a.originalPrice)===Number(e.salePrice||e.originalPrice)));
        p.verification=match?'matched':'mismatch';p.status=match?(p.originalStatus==='accepted'||p.originalStatus==='equal'?'verified':p.originalStatus==='readback_after_partial_error'?'verified_with_original_warning':'original_failed_restored'):'verification_mismatch';
      }catch(e){p.verification='failed';p.verifyError=String(e)}
    });
    rec.status='complete';rec.runFinishedAt=new Date().toISOString();q.phase='checkpoint';
  }
  q.run=(async()=>{try{for(;q.cursor<table.length;q.cursor++){if(!active())throw Error('Stopped or lease expired');await processSku(table[q.cursor]);if(q.pauseAfterBatch){q.phase="paused_after_batch";break;}}}catch(e){q.error=String(e);q.phase='stopped';}finally{q.done=true;}})();
  return {started:true,total:table.length,grouped:true};
}
