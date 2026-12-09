const pace=window.__codexPricingRequestPace||(window.__codexPricingRequestPace={lastStart:0,interval:1000,cooldown:0,tail:Promise.resolve(),limited:false});
pace.limited=false;
async function queryOne(rec){
  const rows=[];let pages=1,total=0;
  try{
    for(let pageNo=1;pageNo<=pages;pageNo++){
      const slot=pace.tail.then(async()=>{const delay=Math.max(pace.lastStart+pace.interval,pace.cooldown)-Date.now();if(delay>0)await new Promise(r=>setTimeout(r,delay));pace.lastStart=Date.now();});pace.tail=slot.catch(()=>{});await slot;
      const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),15000);
      let j,http;try{const r=await fetch('/api/v1/product/listing/shopee/pageList.json',{method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({bsStatusName:'active',orderBy:'create_time',desc:true,timeType:'create_time',startDateStr:'',endDateStr:'',searchType:'sku',inquireType:0,shopeeStatus:'live',status:'active',pageNo,pageSize:300,searchContent:rec.SKU,isOnSearch:true})});http=r.status;j=await r.json();}finally{clearTimeout(timer);}
      if(http===429||/E0901|频繁|频率|限流|too many|too frequent|rate limit/i.test(String(j.code)+' '+j.msg)){pace.limited=true;pace.interval=2000;pace.cooldown=Date.now()+30000;throw Error('rate_limited');}
      if(http!==200||j.code!==0||!Array.isArray(j.data?.page?.rows))throw Error(JSON.stringify({http,code:j.code,msg:j.msg}));
      const p=j.data.page;pages=p.totalPage;total=p.totalSize;
      rows.push(...p.rows.map(r=>({id:r.id,shopId:r.shopId,itemId:r.itemId,store:r.shopName,skus:r.variations?.map(v=>v.variationSku)||[]})));
    }
    if(rows.length!==total)throw Error('pagination_count_mismatch');
    const selected=allowedShopIds===null?rows:rows.filter(p=>allowedShopIds.includes(p.shopId));
    return {sku:rec.SKU,source_row:rec.source_row,target:rec['调价'],status:selected.length?'found':'no_active',total:selected.length,totalAllShops:total,products:selected};
  }catch(e){return {sku:rec.SKU,status:'search_failed',disposition:'skipped_error',error:String(e)};}
}
const results=[];let cursor=0,stop=false;
async function lane(){while(cursor<records.length&&!stop){const result=await queryOne(records[cursor++]);results.push(result);if(pace.limited)stop=true;}}
await lane();
return {results,limited:pace.limited};
