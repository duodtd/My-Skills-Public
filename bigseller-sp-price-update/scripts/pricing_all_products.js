if(typeof pauseResumeAllowed==='undefined'||pauseResumeAllowed!==true)throw Error('USER_REQUEST_PAUSE_NO_REQUEST_SENT');
if(phase==='verify'&&(typeof finalVerification==='undefined'||finalVerification!==true))throw Error('USER_REQUEST_DEFER_VERIFICATION_UNTIL_ALL_SUBMISSIONS_NO_REQUEST_SENT');
const job=typeof taskQueue==='undefined'?null:taskQueue;
function cancelled(){return !!job&&(job.stop||Date.now()>job.leaseUntil);}
function checkpoint(p,r){if(job)job.events.push({key:p.key,...r});}
const pace=window.__codexPricingRequestPace||(window.__codexPricingRequestPace={lastStart:0,interval:1000,cooldown:0,tail:Promise.resolve(),limited:false});
async function request(path,options={}){
 if(cancelled())throw Error('QUEUE_STOPPED_NO_REQUEST_SENT');
 const queued=Date.now();const slot=pace.tail.then(async()=>{
  while(!cancelled()){
   const ms=Math.max(pace.lastStart+pace.interval,pace.cooldown)-Date.now();
   if(ms<=20)break;
   await new Promise(r=>setTimeout(r,Math.max(1,ms-20)));
  }
  pace.limited=false;pace.intervals=(pace.intervals||[]).concat(Date.now()-pace.lastStart).slice(-20);pace.lastStart=Date.now();
 });pace.tail=slot.catch(()=>{});await slot;
 if(cancelled())throw Error('QUEUE_STOPPED_NO_REQUEST_SENT');
 const networkStart=Date.now();
 const c=new AbortController(),timer=setTimeout(()=>c.abort(),15000);
 try{const r=await fetch(path,{credentials:'same-origin',cache:'no-store',...options,signal:c.signal});const j=await r.json();const limited=r.status===429||/E0901|频繁|频率|限流|too many|too frequent|rate limit/i.test(String(j.code)+' '+j.msg);if(limited){pace.limited=true;pace.interval=2000;pace.cooldown=Date.now()+30000;}return {http:r.status,ok:r.ok&&j.code===0,limited,data:j};}finally{clearTimeout(timer);pace.requestTimes=(pace.requestTimes||[]).concat({queuedMs:networkStart-queued,networkMs:Date.now()-networkStart}).slice(-20);}
}
async function detail(p){
 const r=await request('/api/v1/product/listing/shopee/getDiscountPriceInfoById.json?id='+p.id+'&shopId='+p.shopId);
 if(!r.ok||r.data.data?.code!==0)throw Error(JSON.stringify(r));
 const d=r.data.data.data;if(d.id!==p.id||d.shopId!==p.shopId||d.currency!=='THB')throw Error('identity_or_currency_mismatch');return d;
}
async function prepare(p){
 const d=await detail(p);
 if(!d.hasVariation)return {status:'needs_single_variant_review',detail:d};
 const before=d.variationDiscountVoList.map(v=>({id:v.id,sku:v.variationSku,skuId:v.skuId,price:v.price,salePrice:v.salePrice}));
 const matched=before.filter(v=>Object.hasOwn(allTargets,v.sku));
 if(!matched.length)return {status:'no_exact_match',before};
 let targets=Object.fromEntries(matched.map(v=>[v.sku,allTargets[v.sku]]));
 const validation=[],invalidSkus=new Set();
 if(!Number.isSafeInteger(d.discountId)||!d.activityEditVoList?.some(a=>a.discountId===d.discountId&&a.activityStatus==='ongoing'))return {status:'needs_review',before,targets,validation:['no_current_discount'],detail:d};
 for(const v of matched){
  const val=targets[v.sku];
  if(before.filter(x=>x.sku===v.sku).length!==1){validation.push('duplicate_sku:'+v.sku);invalidSkus.add(v.sku);}
  if(!Number.isSafeInteger(v.id)||!Number.isFinite(val)||val<=0||val>=Number(v.price)){validation.push('invalid_target_or_original_price:'+v.sku);invalidSkus.add(v.sku);}
 }
 const deferredTargets=Object.fromEntries(Object.entries(targets).filter(([sku])=>invalidSkus.has(sku)));
 if(invalidSkus.size===Object.keys(targets).length)return {status:'needs_review',before,targets,validation,detail:d};
 targets=Object.fromEntries(Object.entries(targets).filter(([sku])=>!invalidSkus.has(sku)));
 const changes=matched.filter(v=>Object.hasOwn(targets,v.sku)&&Number(v.salePrice)!==targets[v.sku]).map(v=>({sku:v.sku,from:v.salePrice,to:targets[v.sku]}));
 if(!changes.length)return {status:'equal',before,targets,deferredTargets,discountId:d.discountId,changes,validation};
 const payload={id:p.id,shopId:p.shopId,hasVariation:1,discountId:d.discountId,purchaseLimit:d.purchaseLimit??0,salePrice:null,operate:'edit',variationDiscountVoList:before.map(v=>({id:v.id,salePrice:Object.hasOwn(targets,v.sku)?targets[v.sku]:(!v.salePrice||Number(v.salePrice)===Number(v.price)?'':v.salePrice)}))};
 return {status:'prepared',before,targets,deferredTargets,changes,payload,validation,preparedAt:new Date().toISOString()};
}
async function submit(p){
 const r=await request('/api/v1/product/listing/shopee/saveDiscountPriceInfo.json',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({editVos:JSON.stringify(p.payload)}).toString()});
 const accepted=r.ok&&r.data.data===true;
 return {status:accepted?'accepted_pending_readback':r.http===200&&r.data.code!==0&&!r.limited?'platform_rejected':'unknown_pending_readback',response:r,submittedAt:new Date().toISOString()};
}
async function verify(p){
 const d=await detail(p);
 const values=d.variationDiscountVoList||[];
 const checked=Object.entries(p.targets).map(([sku,expected])=>{const m=values.filter(v=>v.variationSku===sku),b=p.before.find(v=>v.sku===sku);return {sku,expected,actual:m[0]?.salePrice,match:m.length===1&&m[0].id===b?.id&&Number(m[0].salePrice)===expected};});
 const preserved=p.before.every(v=>{const a=values.find(x=>x.id===v.id);return a&&Number(a.price)===Number(v.price)&&(Object.hasOwn(p.targets,v.sku)||a.salePrice===v.salePrice);});
 const localMatches=checked.every(x=>x.match)&&preserved&&d.discountId===p.payload.discountId;
 const serverAccepted=p.response?.ok===true&&p.response?.data?.data===true;
 const verified=localMatches&&serverAccepted;
 const status=!serverAccepted?'platform_result_unknown':verified?'verified':'verification_mismatch';
 return {status,verified,checked,preserved,localMatches,verifiedAt:new Date().toISOString()};
}
const results=[];let cursor=0;
async function lane(){while(cursor<products.length&&!cancelled()){
 const p=products[cursor++];let submitting=false,r;
 checkpoint(p,{status:phase==='process'?'processing_in_progress':phase+'_in_progress'});
 try{
  if(phase==='process'){
   const prepared=await prepare(p);checkpoint(p,prepared);
   if(prepared.status==='prepared'&&!cancelled()){
    checkpoint(p,{...prepared,status:'submit_in_progress'});submitting=true;
    r={...prepared,...await submit({...p,...prepared})};
   }else r=prepared;
  }else{
   if(phase==='verify'&&!(p.response?.ok===true&&p.response?.data?.data===true)){
    r={status:p.status==='platform_rejected'?'platform_rejected':'platform_result_unknown'};
   }else{submitting=phase==='submit';r=await (phase==='prepare'?prepare:phase==='submit'?submit:verify)(p);}
  }
 }catch(e){r={status:submitting?'unknown_pending_readback':phase==='process'?'prepare_failed':phase+'_failed',error:String(e)};}
 if(!['prepared','equal','accepted_pending_readback','verified'].includes(r.status)){
  r.disposition='skipped_error';r.skipReason=r.error||r.response?.data?.msg||r.validation?.join(';')||r.status;
  if(['unknown_pending_readback','platform_result_unknown'].includes(r.status))r.outcomeUnknown=true;
 }
 const item={key:p.key,...r};results.push(item);checkpoint(p,r);
 if(job)job.completed=results.length;
}}
await Promise.all(Array.from({length:2},()=>lane()));
return {results,limited:false,timing:{configuredInterval:pace.interval,visibility:document.visibilityState,intervals:pace.intervals,requests:pace.requestTimes}};
