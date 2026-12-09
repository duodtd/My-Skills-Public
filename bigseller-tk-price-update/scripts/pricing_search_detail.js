// Read-only coverage lookup. One candidate per call keeps the Neo run bounded.
const pace=window.__tkCoveragePace||(window.__tkCoveragePace={last:0});
const wait=pace.last+1000-Date.now();if(wait>0)await new Promise(r=>setTimeout(r,wait));pace.last=Date.now();
const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
try{
 const response=await fetch('/api/v1/product/listing/tiktok/getVarStockPrice/'+candidate.id+'.json',{credentials:'same-origin',cache:'no-store',signal:controller.signal});
 if(response.status===401||response.status===403)throw Error('GLOBAL_AUTH_FAILURE');
 const j=await response.json(),d=j.data;
 if(response.status!==200||j.code!==0)throw Error(JSON.stringify({http:response.status,code:j.code,msg:j.msg}));
 if(!d||d.id!==candidate.id||d.shopId!==candidate.shopId||String(d.itemId)!==String(candidate.itemId)||d.bsStatus!==4||d.site!=='TH'||d.currency!=='THB'||!Array.isArray(d.variationEditVos)||!d.variationEditVos.length)throw Error('coverage_detail_identity_or_variants_invalid');
 const before=d.variationEditVos.map(v=>({id:v.id,sku:v.sellerSku,skuId:v.skuId,price:v.originalPrice,stock:v.stock,promotionPrice:v.promotionPrice}));
 if(new Set(before.map(v=>v.id)).size!==before.length||before.some(v=>!Number.isSafeInteger(v.id)||typeof v.sku!=='string'))throw Error('coverage_variant_ids_invalid');
 return {ok:true,product:{...candidate,skus:before.map(v=>v.sku),listingBefore:before,listingComplete:true,listingReadAt:new Date().toISOString(),listingEndpoint:'getVarStockPrice'}};
}catch(e){if(/GLOBAL_AUTH_FAILURE/.test(String(e)))throw e;return {ok:false,error:String(e)};}finally{clearTimeout(timer);}
