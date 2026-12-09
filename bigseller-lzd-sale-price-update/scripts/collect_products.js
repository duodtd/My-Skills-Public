(input) => {
  if(window.__lzdSaleJob && !['verified','prepared'].includes(window.__lzdSaleJob.phase)) throw Error('Existing job: inspect or resume it first');
  const v=[...document.querySelectorAll('*')].map(e=>e.__vue__).find(v=>v?.$options.name==='LazadaRightMain');
  if(!v)throw Error('Lazada listing page required');
  if(!input.targets?.length || !input.sha256)throw Error('Validated source required');
  const allShops=v.shopListData.filter(s=>s.site==='TH'&&s.platform==='lazada');
  const shops=input.shopIds?allShops.filter(s=>input.shopIds.includes(s.id)):allShops;
  if(!shops.length || (input.shopIds&&shops.length!==input.shopIds.length))throw Error('Shop scope cannot be resolved');
  if(input.targets.some(t=>t.shopName) && (shops.length!==1 || input.targets.some(t=>t.shopName!==shops[0].name)))throw Error('Partition shop-specific workbook targets into one exact shop per job');
  const b=window.__lzdSaleJob={input,shops:shops.map(({id,name,site,currency,multiLocation})=>({id,name,site,currency,multiLocation})),phase:'collecting',products:{},searches:[],expandErrors:[],stop:false};
  b.base={bsStatus:4,desc:true,inquireType:2,isTrim:false,lazadaStatus:'active',orderBy:'create_time',pageNo:1,pageSize:300,platformStatus:'active',searchType:'sku'};
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  const read=async url=>{for(let attempt=0;attempt<4;attempt++){const r=await fetch(url,{signal:AbortSignal.timeout(25000)});const j=await r.json();if(j.code===0){await pause(1200);return j;}if(!/frequen|E0901|频繁/i.test(JSON.stringify(j)))throw Error(JSON.stringify(j));await pause(20000*(attempt+1));}throw Error('Rate limit persists');};
  b.promise=(async()=>{try{
    for(let offset=0;offset<input.targets.length;offset+=100){let total=1;
      for(let pageNo=1;pageNo<=total;pageNo++){
        if(b.stop)throw Error('Stopped');
        const q={...b.base,searchContent:input.targets.slice(offset,offset+100).map(x=>x.sku).join(','),pageNo};
        const j=await read('/api/v1/product/listing/lazada/active.json?'+new URLSearchParams(q));
        total=j.data.page.totalPage;
        for(const p of j.data.page.rows)if(p.site==='TH'&&shops.some(s=>s.id===p.shopId))b.products[p.id]=p;
        b.searches.push({offset,page:pageNo,total,totalSize:j.data.page.totalSize});
      }
    }
    b.phase='expanding';b.expandQueue=Object.values(b.products).filter(p=>p.variations.length<p.countVariationNum).map(p=>p.id);b.expandDone=0;
    while(b.expandQueue.length){
      if(b.stop)throw Error('Stopped');
      const id=b.expandQueue[0],p=b.products[id];
      const j=await read('/api/v1/product/listing/lazada/moreVariations.json?'+new URLSearchParams({productId:id,shopId:p.shopId}));
      if(!Array.isArray(j.data))throw Error('Invalid variants');
      p.variations=[...new Map([...p.variations,...j.data].map(x=>[String(x.id),x])).values()];
      if(p.variations.length!==p.countVariationNum)b.expandErrors.push({id,expected:p.countVariationNum,actual:p.variations.length});
      b.expandQueue.shift();b.expandDone++;
    }
    b.phase='expanded';
  }catch(e){b.error=String(e);b.phase='read-error';}})();
  return {started:true,shops:shops.length,targets:input.targets.length};
}
