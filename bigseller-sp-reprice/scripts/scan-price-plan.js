function startPriceScan(table) {
  if (window.__priceScan) throw Error('Existing scan must be inspected first');
  const q=window.__priceScan={cursor:0,done:false,leaseUntil:Date.now()+45000,records:[],errors:[],lastRequest:0};
  q.run=(async()=>{
    try{
      for (;q.cursor<table.length;q.cursor++) {
        if(Date.now()>q.leaseUntil)throw Error('Lease expired');
        const input=table[q.cursor];
        for(let pageNo=1;pageNo<=100;pageNo++){
          await new Promise(r=>setTimeout(r,Math.max(0,q.lastRequest+1000-Date.now())));
          if(Date.now()>q.leaseUntil)throw Error('Lease expired');
          q.lastRequest=Date.now();
          const response=await fetch('/api/v1/product/listing/shopee/pageList.json',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({bsStatusName:'active',orderBy:'create_time',desc:true,timeType:'create_time',startDateStr:'',endDateStr:'',searchType:'sku',inquireType:0,shopeeStatus:'live',status:'active',pageNo,pageSize:300,searchContent:input.sku,isOnSearch:true})});
          const j=await response.json();
          if(!response.ok||j.code!==0){q.errors.push({sku:input.sku,http:response.status,code:j.code,message:j.msg});break;}
          const page=j.data?.page;if(!page||!Array.isArray(page.rows))throw Error('Unexpected page schema');
          // Listing variants may be truncated. Keep all Thai candidate products;
          // startGroupedReprice validates exact SKUs against complete detail.
          const products=page.rows.filter(p=>p.site==='TH').map(p=>({id:p.id,itemId:p.itemId,shopId:p.shopId,shopName:p.shopName,site:p.site,currency:p.currency,hasVariation:p.hasVariation}));
          q.records.push({row:input.row,sku:input.sku,targetOriginalPrice:input.originalPrice,targetSalePrice:input.salePrice,readAt:new Date().toISOString(),pageNo,totalPages:page.totalPage,products});
          if(pageNo>=Number(page.totalPage||1))break;
        }
      }
    }catch(e){q.error=String(e)}finally{q.done=true;}
  })();
  return {started:true,total:table.length};
}
