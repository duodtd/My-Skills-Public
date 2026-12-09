const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const root=__dirname;
let now=Date.now();
class FastDate extends Date{static now(){return now+=1000}}
const responses=[];
const context={window:{},AbortController,Date:FastDate,clearTimeout,console,
  setTimeout:(fn)=>{queueMicrotask(fn);return 1},
  fetch:async(url,options)=>{
    responses.push({url,options});
    if(String(url).includes('pageList')){
      const pageNo=JSON.parse(options.body).pageNo;
      return {ok:true,status:200,json:async()=>({code:0,data:{page:{totalPage:2,rows:[
        {id:pageNo,itemId:'item-'+pageNo,shopId:8,shopName:'S',site:'TH',currency:'THB',hasVariation:1},
        {id:99,itemId:'other',shopId:9,shopName:'X',site:'MY',currency:'MYR',hasVariation:1}
      ]}}})};
    }
    return {ok:true,status:200,json:async()=>({code:0,data:{code:0,data:{id:1,shopId:8,currency:'THB',discountId:7,purchaseLimit:0,hasVariation:1,activityEditVoList:[],variationDiscountVoList:[{id:11,skuId:21,variationSku:'SKU-A',price:100,salePrice:80}]}}})};
  }};
vm.createContext(context);
vm.runInContext(fs.readFileSync(root+'/scan-price-plan.js','utf8'),context);
vm.runInContext(fs.readFileSync(root+'/verify-deferred.js','utf8'),context);
(async()=>{
  const started=context.startPriceScan([{row:2,sku:'SKU-A',originalPrice:100,salePrice:80}]);
  assert.equal(started.started,true);assert.equal(started.total,1);
  await context.window.__priceScan.run;
  assert.equal(context.window.__priceScan.done,true);
  assert.equal(context.window.__priceScan.records.length,2);
  assert.equal(context.window.__priceScan.records.flatMap(r=>r.products).length,2);
  assert(responses.every(r=>String(r.url).startsWith('/api/')));
  const record={batchId:'b1',products:[{id:1,shopId:8,discountId:7,originalStatus:'accepted',status:'submitted',verificationExpected:[{id:11,sku:'SKU-A',originalPrice:100,salePrice:80}]}]};
  const verified=context.startDeferredPriceVerification([record],{concurrency:4});
  assert.equal(verified.started,true);assert.equal(verified.readOnly,true);assert.equal(verified.batches,1);
  await context.window.__repriceBatch.run;
  assert.equal(record.products[0].status,'verified');
  assert.equal(record.products[0].verification,'matched');
  assert.equal(context.window.__repriceBatch.phase,'complete');
  console.log('Offline scan pagination/TH filtering and deferred read-only verification passed.');
})().catch(e=>{console.error(e);process.exit(1)});
