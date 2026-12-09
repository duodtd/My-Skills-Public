() => {
  const b = window.__lzdSaleJob;
  if (b.phase !== 'expanded') throw Error('Expansion is incomplete');
  const targets = new Map(b.input.targets.map(x => [x.sku, x]));
  const same = (a, c) => Number.isFinite(Number(a)) && Number.isFinite(Number(c)) && Math.abs(Number(a)-Number(c)) < 0.000001;
  const num = x => x !== null && x !== '' && Number.isFinite(Number(x));
  b.plan = []; b.records = []; b.updates = {}; b.events = []; b.verify = {};
  const matched = new Set();
  for (const x of Object.values(b.products)) {
    const vs = x.variations;
    const records = vs.filter(v => targets.has(v.sellerSku)).map(v => {
      const t = targets.get(v.sellerSku); matched.add(t.sku);
      return {id:x.id,shopId:x.shopId,shopName:x.shopName,vId:v.id,sku:t.sku,row:t.row,originalPrice:v.price,oldSalePrice:v.salePrice,target:t.salePrice,status:!num(v.price)||Number(v.price)<=t.salePrice?'price_not_below_original':same(v.salePrice,t.salePrice)?'unchanged':'pending'};
    });
    if (!records.length) continue;
    b.records.push(...records);
    const pending = records.filter(r => r.status==='pending');
    if (!pending.length) continue;
    const pure = records.length === vs.length && records.every(r => r.status!=='price_not_below_original' && r.target===records[0].target);
    let exception = vs.length!==Number(x.countVariationNum)?'incomplete_variants':x.bsStatus!==4||x.site!=='TH'?'out_of_scope':null;
    if (!pure) {
      if (x.multiLocation) exception='multiple_warehouses';
      if (vs.some(v=>!num(v.price)||Number(v.price)<=0||!num(v.quantity)||Number(v.quantity)<0)) exception='invalid_existing_values';
      if (Number(x.quantity)>0 && vs.every(v=>Number(v.quantity)===0)) exception='inconsistent_existing_quantity';
    }
    if (exception) {for(const r of pending){r.status='product_exception';r.reason=exception;} continue;}
    const changed=new Map(pending.map(r=>[String(r.vId),r.target]));
    const payload=pure?{id:x.id,modifyType:'change',valueType:null,basicType:null,value:records[0].target}:{id:x.id,skus:vs.map(v=>({vId:v.id,price:v.price,salePrice:changed.has(String(v.id))?changed.get(String(v.id)):v.salePrice,stock:v.quantity}))};
    b.plan.push({id:x.id,shopId:x.shopId,shopName:x.shopName,method:pure?'sale_only':'full_variants',payload,changedVids:pending.map(r=>r.vId)});
  }
  b.unmatched=b.input.targets.filter(t=>!matched.has(t.sku));
  b.phase='prepared';
  b.summary={inputSKU:targets.size,matchedSKU:matched.size,unmatchedSKU:b.unmatched.length,candidateProducts:Object.keys(b.products).length,matchedProducts:new Set(b.records.map(r=>r.id)).size,matchedShops:new Set(b.records.map(r=>r.shopId)).size,targetVariants:b.records.length,planProducts:b.plan.length,methods:b.plan.reduce((a,p)=>(a[p.method]=(a[p.method]||0)+1,a),{}),statuses:b.records.reduce((a,r)=>(a[r.status]=(a[r.status]||0)+1,a),{})};
  return b.summary;
}
