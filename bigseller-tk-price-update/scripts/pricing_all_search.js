const pace=window.__codexPricingRequestPace||(window.__codexPricingRequestPace={lastStart:0,interval:1000,cooldown:0,tail:Promise.resolve()});
pace.limited=false;
async function queryOne(rec){
 const rows=[];let pages=1,total=0;
 try{
  if(!Number.isFinite(rec['调价'])||rec['调价']<30)throw Error('target_below_30_or_invalid');
  for(let pageNo=1;pageNo<=pages;pageNo++){
   const slot=pace.tail.then(async()=>{const delay=Math.max(pace.lastStart+pace.interval,pace.cooldown)-Date.now();if(delay>0)await new Promise(r=>setTimeout(r,delay));pace.lastStart=Date.now();});pace.tail=slot.catch(()=>{});await slot;
   const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);let j,http;
   try{const r=await fetch('/api/v1/product/listing/tiktok/pageList.json',{method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({bsStatusName:'active',orderBy:'create_time',desc:true,timeType:'create_time',startDateStr:'',endDateStr:'',searchType:'sku',inquireType:0,tiktokStatus:4,bsStatus:4,pageNo,pageSize:300,searchContent:rec.SKU,isOnSearch:true})});http=r.status;j=await r.json();}finally{clearTimeout(timer);}
   if(http===401||http===403)throw Error('GLOBAL_AUTH_FAILURE');
   if(http===429||/E0901|频繁|频率|限流|too many|too frequent|rate limit/i.test(String(j.code)+' '+j.msg)){pace.limited=true;pace.interval=2000;pace.cooldown=Date.now()+30000;throw Error('rate_limited');}
   if(http!==200||j.code!==0||!Array.isArray(j.data?.page?.rows))throw Error(JSON.stringify({http,code:j.code,msg:j.msg}));
   const p=j.data.page;pages=p.totalPage;total=p.totalSize;
   if(!Number.isSafeInteger(pages)||pages<0||pages>100||!Number.isSafeInteger(total))throw Error('invalid_pagination');
   rows.push(...p.rows.map(r=>({id:r.id,shopId:r.shopId,itemId:r.itemId,store:r.shopName,site:r.site,currency:r.currency,bsStatus:r.bsStatus,multiWarehouse:r.multiWarehouse,productMultiWarehouse:r.productMultiWarehouse,skus:(r.variations||[]).map(v=>v.sellerSku),listingComplete:Array.isArray(r.variations)&&r.variations.length>0&&Number(r.countVariationNum)===r.variations.length,listingBefore:(r.variations||[]).map(v=>({id:v.id,sku:v.sellerSku,skuId:v.skuId,price:v.originalPrice,stock:v.stock,promotionPrice:v.promotionPrice})),listingReadAt:new Date().toISOString()})));
  }
  if(rows.length!==total)throw Error('pagination_count_mismatch');
  const scoped=rows.filter(p=>allowedShopIds===null||allowedShopIds.includes(p.shopId));
  const selected=scoped.filter(p=>p.skus.includes(rec.SKU));
  const pendingCandidates=scoped.filter(p=>!p.skus.includes(rec.SKU)&&!p.listingComplete);
  return {sku:rec.SKU,source_row:rec.source_row,target:rec['调价'],status:pendingCandidates.length?'search_incomplete':selected.length?'found':'no_active',total:selected.length,totalAllShops:total,products:selected,pendingCandidates};
 }catch(e){if(/GLOBAL_AUTH_FAILURE/.test(String(e)))throw e;return {sku:rec.SKU,status:'search_failed',disposition:'skipped_error',error:String(e)};}
}
const results=[];
for(const rec of records){results.push(await queryOne(rec));if(pace.limited)break;}
return {results,limited:pace.limited};
