if(typeof pauseResumeAllowed==='undefined'||pauseResumeAllowed!==true)throw Error('EXECUTION_NOT_AUTHORIZED');
if(phase==='verify'&&(typeof finalVerification==='undefined'||finalVerification!==true))throw Error('FINAL_VERIFICATION_NOT_READY');
const job=typeof taskQueue==='undefined'?null:taskQueue;
function cancelled(){return !!job&&(job.stop||Date.now()>job.leaseUntil);}
function checkpoint(p,r){if(job)job.events.push({key:p.key,...r});}
const pace=window.__codexPricingRequestPace||(window.__codexPricingRequestPace={lastStart:0,interval:1000,cooldown:0,tail:Promise.resolve()});
// Reads and writes have independent start queues; keep the shared cooldown and circuit breaker.
const readPace=window.__tkPriceReadPace||(window.__tkPriceReadPace={lastStart:0,interval:Math.min(pace.interval,250),tail:Promise.resolve()});
const writePace=window.__tkPriceWritePace||(window.__tkPriceWritePace={lastStart:0,interval:pace.interval,tail:Promise.resolve()});
const options=typeof executionOptions==='undefined'?{}:executionOptions;
const fixedMode=options.rate_limit_policy==='skip_without_backoff'&&Number.isFinite(options.fixed_submit_interval_ms)&&options.fixed_submit_interval_ms>=250;
if(fixedMode){writePace.interval=options.fixed_submit_interval_ms;pace.cooldown=0;if(job)job.concurrencyLimit=2;}
async function request(path,options={}){
 if(cancelled())throw Error('QUEUE_STOPPED_NO_REQUEST_SENT');
 const queue=path.endsWith('/updateStockAndPrice.json')?writePace:readPace;
 const slot=queue.tail.then(async()=>{const ms=Math.max(queue.lastStart+queue.interval,pace.cooldown)-Date.now();if(ms>0)await new Promise(r=>setTimeout(r,ms));if(cancelled())throw Error('QUEUE_STOPPED_NO_REQUEST_SENT');queue.lastStart=Date.now();});queue.tail=slot.catch(()=>{});await slot;
 if(cancelled())throw Error('QUEUE_STOPPED_NO_REQUEST_SENT');
 const c=new AbortController(),timer=setTimeout(()=>c.abort(),15000);
 try{
  const r=await fetch(path,{credentials:'same-origin',cache:'no-store',...options,signal:c.signal});
  if(r.status===401||r.status===403){if(job)job.stop=true;throw Error('GLOBAL_AUTH_FAILURE');}
  const j=await r.json();pace.transportFailures=0;
  const limited=r.status===429||/E0901|频繁|频率|限流|too many|too frequent|rate limit/i.test(String(j.code)+' '+j.msg);
  if(limited&&!fixedMode){pace.interval=2000;queue.interval=Math.min(6000,Math.max(queue===writePace?2000:1000,queue.interval*1.5));pace.cooldown=Date.now()+30000;if(job)job.concurrencyLimit=2;}
  return {http:r.status,ok:r.ok&&j.code===0,limited,data:j};
 }catch(e){pace.transportFailures=(pace.transportFailures||0)+1;if(pace.transportFailures>=3&&job)job.stop=true;throw e;}finally{clearTimeout(timer);}
}
async function detail(p){
 const r=await request('/api/v1/product/listing/tiktok/getVarStockPrice/'+p.id+'.json');
 if(!r.ok)throw Error(JSON.stringify(r));
 const d=r.data.data;
 if(!d||d.id!==p.id||d.shopId!==p.shopId||String(d.itemId)!==String(p.itemId)||d.currency!=='THB'||d.site!=='TH'||d.bsStatus!==4)throw Error('identity_currency_or_active_status_mismatch');
 return d;
}
async function prepare(p){
 const d=await detail(p),values=d.variationEditVos;
 if(!Array.isArray(values)||!values.length)return {status:'needs_review',validation:['empty_variations']};
 const before=values.map(v=>({id:v.id,sku:v.sellerSku,skuId:v.skuId,price:v.originalPrice,stock:v.stock,promotionPrice:v.promotionPrice}));
 const matched=before.filter(v=>Object.hasOwn(allTargets,v.sku));
 let targets=Object.fromEntries(matched.map(v=>[v.sku,allTargets[v.sku]]));
 if(!matched.length)return {status:'no_exact_match',before,targets};
 if(p.multiWarehouse===1||p.productMultiWarehouse===1||d.multiWarehouse===1||values.some(v=>v.multiWarehouseStock!=null&&(!Array.isArray(v.multiWarehouseStock)||v.multiWarehouseStock.length)))return {status:'needs_review',before,targets,validation:['multi_warehouse_structure_unverified']};
 if(new Set(before.map(v=>v.id)).size!==before.length||before.some(v=>!Number.isSafeInteger(v.id)||!Number.isFinite(v.price)||v.price<0||!Number.isFinite(v.stock)||v.stock<0))return {status:'needs_review',before,targets,validation:['invalid_variant_id_price_or_stock']};
 const validation=[],invalid=new Set();
 for(const v of matched){if(before.filter(x=>x.sku===v.sku).length!==1){invalid.add(v.sku);validation.push('duplicate_sku:'+v.sku);}if(!Number.isFinite(targets[v.sku])||targets[v.sku]<30){invalid.add(v.sku);validation.push('target_below_30_or_invalid:'+v.sku);}}
 const deferredTargets=Object.fromEntries(Object.entries(targets).filter(([sku])=>invalid.has(sku)));
 targets=Object.fromEntries(Object.entries(targets).filter(([sku])=>!invalid.has(sku)));
 if(!Object.keys(targets).length)return {status:'needs_review',before,targets,deferredTargets,validation};
 const changes=before.filter(v=>Object.hasOwn(targets,v.sku)&&v.price!==targets[v.sku]).map(v=>({sku:v.sku,from:v.price,to:targets[v.sku]}));
 if(!changes.length)return {status:'equal',before,targets,deferredTargets,changes,validation};
 const payload={productId:p.id,editVo:before.map(v=>({id:v.id,price:Object.hasOwn(targets,v.sku)?targets[v.sku]:v.price,stock:v.stock}))};
 return {status:'prepared',before,targets,deferredTargets,changes,validation,payload,preparedAt:new Date().toISOString()};
}
async function submit(p){
 const r=await request('/api/v1/product/listing/tiktok/updateStockAndPrice.json',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({productId:String(p.payload.productId),editVo:JSON.stringify(p.payload.editVo)}).toString()});
 const accepted=r.ok&&r.data.data===true;
 return {status:accepted?'accepted_pending_readback':r.http===200&&r.data.code!==0?'platform_rejected':'unknown_pending_readback',response:r,submittedAt:new Date().toISOString()};
}
const verificationListings=new Map();
async function listingForVerification(sku){
 if(!verificationListings.has(sku))verificationListings.set(sku,(async()=>{
  const rows=[];let pages=1,total=0;
  for(let pageNo=1;pageNo<=pages;pageNo++){
   const r=await request('/api/v1/product/listing/tiktok/pageList.json',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({bsStatusName:'active',orderBy:'create_time',desc:true,timeType:'create_time',startDateStr:'',endDateStr:'',searchType:'sku',inquireType:0,tiktokStatus:4,bsStatus:4,pageNo,pageSize:300,searchContent:sku,isOnSearch:true})});
   const pg=r.data?.data?.page;if(!r.ok||!Array.isArray(pg?.rows))throw Error('verification_listing_failed');
   total=pg.totalSize;pages=pg.totalPage;if(!Number.isSafeInteger(pages)||pages<0||pages>100)throw Error('verification_pagination_invalid');rows.push(...pg.rows);
  }
  if(total!==rows.length)throw Error('verification_pagination_count_mismatch');
  return {rows,readAt:new Date().toISOString()};
 })());
 return verificationListings.get(sku);
}
async function verificationDetail(p){
 // Every listing read occurs only in the final verification phase, after all writes.
 const sku=Object.keys(p.targets||{}).sort()[0];
 if(sku){
  try{
   const listing=await listingForVerification(sku),matched=listing.rows.filter(x=>x.id===p.id&&x.shopId===p.shopId);
   const d=matched[0],v=d?.variations;
   if(matched.length===1&&String(d.itemId)===String(p.itemId)&&d.site==='TH'&&d.currency==='THB'&&d.bsStatus===4&&Array.isArray(v)&&v.length>0&&Number(d.countVariationNum)===v.length&&new Set(v.map(x=>x.id)).size===v.length&&v.some(x=>x.sellerSku===sku)&&v.every(x=>Number.isSafeInteger(x.id)&&Number.isFinite(x.originalPrice)&&Number.isFinite(x.stock)))return {...d,variationEditVos:v,verificationEndpoint:'pageList.json',verificationSearchSku:sku,verificationReadAt:listing.readAt};
  }catch(e){if(cancelled())throw e;}
 }
 return {...await detail(p),verificationEndpoint:'getVarStockPrice'};
}
async function verify(p){
 const d=await verificationDetail(p),values=d.variationEditVos||[];
 const checked=Object.entries(p.targets).map(([sku,expected])=>{const m=values.filter(v=>v.sellerSku===sku),b=p.before.find(v=>v.sku===sku);return {sku,expected,actual:m[0]?.originalPrice,match:m.length===1&&m[0].id===b?.id&&m[0].originalPrice===expected};});
 const preserved=p.before.every(v=>{const a=values.find(x=>x.id===v.id);return a&&a.sellerSku===v.sku&&(Object.hasOwn(p.targets,v.sku)||a.originalPrice===v.price);});
 const stockChanges=p.before.flatMap(v=>{const a=values.find(x=>x.id===v.id);return a&&a.stock!==v.stock?[{sku:v.sku,before:v.stock,after:a.stock}]:[];});
 const promotionChanges=p.before.flatMap(v=>{const a=values.find(x=>x.id===v.id);return a&&a.promotionPrice!==v.promotionPrice?[{sku:v.sku,before:v.promotionPrice,after:a.promotionPrice}]:[];});
 const serverAccepted=p.response?.ok===true&&p.response?.data?.data===true;
 const verified=serverAccepted&&checked.every(x=>x.match)&&preserved;
 return {status:verified?'verified':'verification_mismatch',verified,checked,preserved,stockChanges,promotionChanges,verificationEndpoint:d.verificationEndpoint,verificationSearchSku:d.verificationSearchSku,verificationReadAt:d.verificationReadAt||new Date().toISOString(),verifiedAt:new Date().toISOString()};
}
const results=[];let cursor=0;
async function lane(laneIndex){while(cursor<products.length&&!cancelled()){
 if(laneIndex>=(job?.concurrencyLimit||(pace.interval>1000?2:4)))return;
 const p=products[cursor++];let submitting=false,r;
 checkpoint(p,{status:phase==='process'?'processing_in_progress':'verify_in_progress'});
 try{
  if(phase==='process'){
   const prepared=await prepare(p);checkpoint(p,prepared);
   if(prepared.status==='prepared'&&!cancelled()){
    checkpoint(p,{...prepared,status:'submit_in_progress'});submitting=true;
    r={...prepared,...await submit({...p,...prepared})};
   }else r=prepared;
  }else if(phase==='verify'&&p.response?.ok===true&&p.response?.data?.data===true)r=await verify(p);
  else r={status:'platform_result_unknown',error:'no_explicit_success_response'};
 }catch(e){r={status:submitting?'unknown_pending_readback':phase==='process'?'prepare_failed':'verify_failed',error:String(e)};}
 if(!['prepared','equal','accepted_pending_readback','verified'].includes(r.status)){
  r.disposition='skipped_error';r.skipReason=r.error||r.response?.data?.msg||r.validation?.join(';')||r.status;
  if(['unknown_pending_readback','platform_result_unknown'].includes(r.status))r.outcomeUnknown=true;
 }
 results.push({key:p.key,...r});checkpoint(p,r);if(job)job.completed=results.length;
}}
await Promise.all(Array.from({length:4},(_,i)=>lane(i)));
return {results,limited:false};
