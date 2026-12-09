function startDeferredPriceVerification(records,options={}) {
  if(window.__repriceBatch&&!window.__repriceBatch.done)throw Error('Submission queue still running');
  const q=window.__repriceBatch={cursor:0,phase:'verify',done:false,stop:false,leaseUntil:Date.now()+45000,interval:1000,concurrency:Math.max(1,Math.min(4,options.concurrency||4)),records:[],pendingBackup:null};
  const active=()=>!q.stop&&Date.now()<q.leaseUntil;
  async function detail(p){
    if(!active())throw Error('Stopped or lease expired');
    const slot=Math.max(Date.now(),q.nextRequestAt||0,q.cooldownUntil||0);q.nextRequestAt=slot+q.interval;
    if(slot>Date.now())await new Promise(r=>setTimeout(r,slot-Date.now()));
    if(!active())throw Error('Stopped or lease expired');
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
    try{
      const r=await fetch('/api/v1/product/listing/shopee/getDiscountPriceInfoById.json?id='+p.id+'&shopId='+p.shopId,{credentials:'same-origin',cache:'no-store',signal:controller.signal});
      const j=await r.json();
      if(r.status===429||/E0901|too frequent|rate limit|操作频繁|请求频繁/i.test(JSON.stringify(j))){q.interval=2000;q.concurrency=Math.min(q.concurrency,2);q.cooldownUntil=Date.now()+30000;await new Promise(r=>setTimeout(r,30000));throw Error('Verification rate limited: '+JSON.stringify(j));}
      const d=j.data?.data;
      if(!r.ok||j.code!==0||j.data?.code!==0||!d||d.id!==p.id||d.shopId!==p.shopId||d.currency!=='THB')throw Error('Verification identity/schema/error: '+JSON.stringify(j));
      return {discountId:d.discountId,purchaseLimit:d.purchaseLimit,hasVariation:d.hasVariation,activities:d.activityEditVoList,variants:(d.variationDiscountVoList||[]).map(v=>({id:v.id,skuId:v.skuId,sku:v.variationSku,originalPrice:v.price,salePrice:v.salePrice}))};
    }finally{clearTimeout(timer);}
  }
  async function verifyRecord(rec){
    rec.status='verifying';q.records.push(rec);
    const items=rec.products.filter(p=>p.verificationExpected&&!['verified','verified_with_original_warning','original_failed_restored','verification_mismatch'].includes(p.status)&&p.verification!=='failed');
    let index=0;
    await Promise.all(Array.from({length:Math.min(q.concurrency,items.length)},async()=>{
      while(index<items.length){
        if(!active())throw Error('Stopped or lease expired');
        const p=items[index++];
        try{
          p.after=await detail(p);const expected=p.verificationExpected;
          const match=p.after.discountId===p.discountId&&p.after.variants.length===expected.length&&expected.every(e=>p.after.variants.some(a=>a.id===e.id&&a.sku===e.sku&&Number(a.originalPrice)===Number(e.originalPrice)&&Number(a.salePrice||a.originalPrice)===Number(e.salePrice||e.originalPrice)));
          p.verification=match?'matched':'mismatch';
          p.status=match?(p.originalStatus==='accepted'||p.originalStatus==='equal'?'verified':p.originalStatus==='readback_after_partial_error'?'verified_with_original_warning':'original_failed_restored'):'verification_mismatch';
          p.verifiedAt=new Date().toISOString();
        }catch(e){
          if(!active())throw e;
          p.verification='failed';p.verifyError=String(e);
        }
      }
    }));
    rec.status='complete';rec.runFinishedAt=new Date().toISOString();
  }
  q.run=(async()=>{try{for(;q.cursor<records.length;q.cursor++){if(!active())throw Error('Stopped or lease expired');await verifyRecord(records[q.cursor]);}q.phase='complete';}catch(e){q.error=String(e);q.phase='stopped';}finally{q.done=true;}})();
  return {started:true,readOnly:true,batches:records.length};
}
