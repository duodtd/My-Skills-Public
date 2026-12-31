() => {
  const b=window.__lzdSaleJob;
  if(b.running)throw Error('Writes still running');
  const ids=[...new Set((b.readIds||[]).map(String))], idSet=new Set(ids);
  if(!ids.length||ids.some(id=>!b.products[id]||!b.records.some(r=>String(r.id)===id)))throw Error('Explicit known product IDs required');
  const skus=[...new Set(ids.flatMap(id=>b.records.filter(r=>String(r.id)===id).map(r=>r.sku)))];
  b.phase='reading-selected';b.selectedRead={ids,skus,products:{},pages:[],errors:[]};
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  const read=async url=>{for(let n=0;n<4;n++){const response=await fetch(url,{signal:AbortSignal.timeout(25000)});const j=await response.json();if(response.ok&&j.code===0){await pause(1200);return j;}if(!/frequen|E0901|频繁/i.test(JSON.stringify(j)))throw Error(JSON.stringify(j));await pause(Math.min(60000,20000*(n+1)));}throw Error('Persistent read rate limit');};
  b.promise=(async()=>{try{
    for(const state of ['active','soldOut','inactive','deleted']){
      const missing=ids.filter(id=>!b.selectedRead.products[id]);if(!missing.length)break;
      const ms=state==='active'?skus:[...new Set(missing.flatMap(id=>b.records.filter(r=>String(r.id)===id).map(r=>r.sku)))];
      for(let offset=0;offset<ms.length;offset+=100){let total=1;for(let pageNo=1;pageNo<=total;pageNo++){
        const q={...b.base,inquireType:2,lazadaStatus:state,platformStatus:state,searchContent:ms.slice(offset,offset+100).join(','),pageNo};
        const j=await read('/api/v1/product/listing/lazada/active.json?'+new URLSearchParams(q));total=j.data.page.totalPage;
        for(const x of j.data.page.rows)if(idSet.has(String(x.id))&&!b.selectedRead.products[x.id]){x.readState=state;b.selectedRead.products[x.id]=x;}
        b.selectedRead.pages.push({state,offset,pageNo,total});
      }}
    }
    for(const x of Object.values(b.selectedRead.products)){
      if(x.variations.length<x.countVariationNum){const j=await read('/api/v1/product/listing/lazada/moreVariations.json?'+new URLSearchParams({productId:x.id,shopId:x.shopId}));x.variations=[...new Map([...x.variations,...j.data].map(v=>[String(v.id),v])).values()];}
      if(x.variations.length!==Number(x.countVariationNum))b.selectedRead.errors.push({id:x.id,type:'incomplete_variants'});
    }
    b.selectedRead.missing=ids.filter(id=>!b.selectedRead.products[id]);
    b.selectedRead.at=new Date().toISOString();b.phase='selected-read-complete';
  }catch(e){b.phase='selected-read-error';b.selectedRead.error=String(e);}})();
  return {started:true,products:ids.length,skus:skus.length};
}
