() => {
  const b=window.__lzdSaleJob;
  if(b.running || b.phase!=='update-complete') throw Error('Updates incomplete');
  b.phase='verifying';b.verifyProducts={};b.verifySearches=[];b.verifyExpand=[];b.verifyExpanded=0;b.verifyErrors=[];
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  const read=async url=>{for(let n=0;n<4;n++){try{const r=await fetch(url,{signal:AbortSignal.timeout(25000)});const j=await r.json();if(j.code===0){await pause(1100);return j;}if(!/frequen|E0901|频繁/i.test(JSON.stringify(j)))throw Error(JSON.stringify(j));}catch(e){if(n===3)throw e;}await pause(20000*(n+1));}throw Error('Read rate limit persists');};
  b.promise=(async()=>{try{
    for(let offset=0;offset<b.input.targets.length;offset+=100){
      let total=1;
      for(let pageNo=1;pageNo<=total;pageNo++){
        if(b.stop)throw Error('Stopped');
        const q={...b.base,inquireType:2,searchContent:b.input.targets.slice(offset,offset+100).map(x=>x.sku).join(','),pageNo};
        const j=await read('/api/v1/product/listing/lazada/active.json?'+new URLSearchParams(q));
        total=j.data.page.totalPage;
        for(const x of j.data.page.rows)if(b.products[x.id])b.verifyProducts[x.id]=x;
        b.verifySearches.push({offset,pageNo,total});
      }
    }
    b.verifyMissing=Object.keys(b.products).filter(id=>!b.verifyProducts[id]);
    b.verifyExpand=Object.values(b.verifyProducts).filter(x=>x.variations.length<x.countVariationNum).map(x=>x.id);
    for(const id of b.verifyExpand){
      if(b.stop)throw Error('Stopped');
      const x=b.verifyProducts[id];
      const j=await read('/api/v1/product/listing/lazada/moreVariations.json?'+new URLSearchParams({productId:x.id,shopId:x.shopId}));
      x.variations=[...new Map([...x.variations,...j.data].map(v=>[String(v.id),v])).values()];
      if(x.variations.length!==x.countVariationNum)b.verifyErrors.push({id,error:'incomplete_variants'});
      b.verifyExpanded++;
    }
    const plans=new Map(b.plan.map(p=>[p.id,p]));
    const near=(a,c)=>a===c||(a!==null&&c!==null&&a!==''&&c!==''&&Math.abs(Number(a)-Number(c))<0.000001);
    for(const old of Object.values(b.products)){
      const x=b.verifyProducts[old.id],p=plans.get(old.id);
      if(!x){b.verify[old.id]={status:'missing_from_active'};continue;}
      const actual=new Map(x.variations.map(v=>[String(v.id),v]));
      const change=p?new Set(p.changedVids.map(String)):new Set();
      const issues=[];let targetMatch=true;
      for(const v of old.variations){
        const now=actual.get(String(v.id));
        if(!now){issues.push({vId:v.id,sku:v.sellerSku,type:'variant_missing'});targetMatch=false;continue;}
        if(now.sellerSku!==v.sellerSku)issues.push({vId:v.id,type:'sku_changed'});
        if(!near(now.price,v.price))issues.push({vId:v.id,sku:v.sellerSku,type:'original_price_changed',before:v.price,after:now.price});
        if(change.has(String(v.id))){
          const target=p.method==='sale_only'?p.payload.value:p.payload.skus.find(k=>String(k.vId)===String(v.id)).salePrice;
          if(!near(now.salePrice,target)){targetMatch=false;issues.push({vId:v.id,sku:v.sellerSku,type:'target_mismatch',target,actual:now.salePrice});}
        }else if(!near(now.salePrice,v.salePrice))issues.push({vId:v.id,sku:v.sellerSku,type:'untargeted_sale_price_changed',before:v.salePrice,after:now.salePrice});
      }
      b.verify[old.id]={status:issues.length?'mismatch':'matched',targetMatch,issues};
    }
    b.phase='verified';b.verifiedAt=new Date().toISOString();
  }catch(e){b.phase='verify-error';b.verifyError=String(e);}})();
  return {started:true};
}
