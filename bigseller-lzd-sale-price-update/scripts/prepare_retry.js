() => {
  const b=window.__lzdSaleJob,s=b.selectedRead;
  if(b.running||b.phase!=='selected-read-complete'||s.errors.length||s.missing.length)throw Error('Fresh read incomplete');
  const targets=new Map(b.input.targets.map(t=>[t.sku,t.salePrice]));
  const same=(x,y)=>x===y||(x!==null&&y!==null&&Math.abs(Number(x)-Number(y))<0.000001);
  const num=x=>x!==null&&x!==''&&Number.isFinite(Number(x));
  const plans=[],blocked=[];
  for(const id of s.ids){
    if(b.updates[id]?.status!=='rate-limited-skipped')throw Error('Not rate limited: '+id);
    const x=s.products[id],prior=b.plan.find(p=>String(p.id)===id),old=b.products[id];
    if(!prior||x.shopId!==old.shopId||x.site!=='TH'||x.bsStatus!==4||(x.readState!=='active'&&!(x.readState==='soldOut'&&(b.syncScope||[]).map(String).includes(id)))) {blocked.push({id,reason:'商品已不在泰国在售范围'});continue;}
    if(x.variations.length!==Number(x.countVariationNum)||x.variations.length!==old.variations.length||x.variations.some(v=>!old.variations.some(a=>String(a.id)===String(v.id)&&a.sellerSku===v.sellerSku&&same(a.price,v.price)))){blocked.push({id,reason:'原价或变种信息自备份后发生变化'});continue;}
    const change=new Set(prior.changedVids.map(String));
    if(x.variations.some(v=>change.has(String(v.id))&&(!num(v.price)||targets.get(v.sellerSku)>=Number(v.price)))){blocked.push({id,reason:'目标促销价不低于当前原价'});continue;}
    if(prior.method==='full_variants'&&(x.multiLocation||x.variations.some(v=>!num(v.price)||!num(v.quantity)||Number(v.quantity)<0)||(Number(x.quantity)>0&&x.variations.every(v=>Number(v.quantity)===0)))){blocked.push({id,reason:'当前完整变种库存或价格数据异常'});continue;}
    const payload=prior.method==='sale_only'?{...prior.payload}:{id:x.id,skus:x.variations.map(v=>({vId:v.id,price:v.price,salePrice:change.has(String(v.id))?targets.get(v.sellerSku):v.salePrice,stock:v.quantity}))};
    plans.push({...prior,payload});
  }
  b.retryPrepared={ids:plans.map(p=>String(p.id)),plans,products:Object.values(s.products),blocked,previousResults:Object.fromEntries(s.ids.map(id=>[id,b.updates[id]])),at:new Date().toISOString()};
  return {ready:plans.length,blocked};
}
