const fs=require('fs'),vm=require('vm'),assert=require('assert');
const code=fs.readFileSync(__dirname+'/pricing_all_products.js','utf8');
const searchCode=fs.readFileSync(__dirname+'/pricing_all_search.js','utf8');
const product={key:'1:2',id:2,shopId:1,itemId:'9000000000000000001',store:'test',site:'TH',currency:'THB',multiWarehouse:0,productMultiWarehouse:0};
const base={id:2,shopId:1,itemId:product.itemId,currency:'THB',site:'TH',bsStatus:4,variationEditVos:[{id:11,sellerSku:'A',skuId:'901',originalPrice:42,stock:24,promotionPrice:null},{id:12,sellerSku:'B',skuId:'902',originalPrice:45,stock:9,promotionPrice:null},{id:13,sellerSku:'C',skuId:'903',originalPrice:22,stock:3,promotionPrice:null}]};
async function run(targets,{detail=base,reject=false,unknown=false,phase='process',p=product,ps,listing,lease=true,options={}}={}){
 const calls=[],job={events:[],completed:0,stop:false,leaseUntil:lease?Date.now()+60000:0};
 const ctx={window:{__codexPricingRequestPace:{lastStart:0,interval:0,cooldown:0,tail:Promise.resolve()}},pauseResumeAllowed:true,finalVerification:true,products:ps||[p],allTargets:targets,phase,taskQueue:job,URLSearchParams,AbortController,setTimeout,clearTimeout,fetch:async(url,opts)=>{calls.push({url,opts});if(url.includes('pageList')&&listing)return {status:200,ok:true,json:async()=>({code:0,data:{page:structuredClone(listing[JSON.parse(opts.body).pageNo-1])}})};if(url.includes('getVarStockPrice'))return {status:200,ok:true,json:async()=>({code:0,data:structuredClone(detail)})};if(unknown)throw Error('connection lost');return {status:200,ok:true,json:async()=>reject?({code:123,msg:reject==='limited'?'Too many requests':'platform rejected'}):({code:0,data:true})};}};
 ctx.executionOptions=options;
 const result=await vm.runInNewContext('(async()=>{'+code+'})()',ctx);return {result:JSON.parse(JSON.stringify(result)),calls,job,pacing:ctx.window};
}
(async()=>{
 let r=await run({A:39,B:40,C:29});let item=r.result.results[0];assert.equal(item.status,'accepted_pending_readback');const payload=JSON.parse(new URLSearchParams(r.calls[1].opts.body).get('editVo'));assert.deepEqual(payload,[{id:11,price:39,stock:24},{id:12,price:40,stock:9},{id:13,price:22,stock:3}]);assert.equal(r.calls.length,2);
 r=await run({A:42});assert.equal(r.result.results[0].status,'equal');assert.equal(r.calls.length,1);
 r=await run({A:29});assert.equal(r.result.results[0].status,'needs_review');assert.equal(r.calls.length,1);
 r=await run({A:30});assert.equal(r.result.results[0].status,'accepted_pending_readback');
 r=await run({A:39},{reject:true});assert.equal(r.result.results[0].status,'platform_rejected');assert.equal(r.calls.length,2);
 r=await run({A:39},{reject:'limited',options:{fixed_submit_interval_ms:750,rate_limit_policy:'skip_without_backoff'}});assert.equal(r.result.results[0].status,'platform_rejected');assert.equal(r.result.results[0].response.limited,true);assert.equal(r.pacing.__tkPriceWritePace.interval,750);assert.equal(r.job.concurrencyLimit,2);assert.equal(r.pacing.__codexPricingRequestPace.cooldown,0);
 r=await run({A:39},{unknown:true});assert.equal(r.result.results[0].status,'unknown_pending_readback');assert.equal(r.calls.length,2);
 r=await run({A:39},{detail:{...base,multiWarehouse:1}});assert.equal(r.result.results[0].status,'needs_review');assert.equal(r.calls.length,1);
 r=await run({A:39},{detail:{...base,shopId:9}});assert.equal(r.result.results[0].status,'prepare_failed');assert.equal(r.calls.length,1);
 r=await run({A:39},{lease:false});assert.equal(r.calls.length,0);
 const updated=structuredClone(base);updated.variationEditVos[0].originalPrice=39;updated.variationEditVos[1].originalPrice=40;
 r=await run({A:39,B:40},{phase:'verify',p:{...product,...item},detail:updated});assert.equal(r.result.results[0].status,'verified');
 const row={...updated,variations:updated.variationEditVos,countVariationNum:3};delete row.variationEditVos;
 const p2={...product,...item,key:'1:3',id:3,itemId:'9000000000000000002'};
 r=await run({A:39,B:40},{phase:'verify',ps:[{...product,...item},p2],listing:[{rows:[row,{...row,id:3,itemId:p2.itemId}],totalPage:1,totalSize:2}]});assert.equal(r.calls.length,1);assert(r.result.results.every(x=>x.status==='verified'&&x.verificationEndpoint==='pageList.json'));assert.equal(r.job.completed,2);
 r=await run({A:39,B:40},{phase:'verify',p:{...product,...item},detail:updated,listing:[{rows:[{...row,countVariationNum:99}],totalPage:1,totalSize:1}]});assert.equal(r.calls.length,2);assert.equal(r.result.results[0].status,'verified');assert.equal(r.result.results[0].verificationEndpoint,'getVarStockPrice');
 r=await run({A:39,B:40},{phase:'verify',ps:[{...product,...item},p2],listing:[{rows:[row],totalPage:2,totalSize:2},{rows:[{...row,id:3,itemId:p2.itemId}],totalPage:2,totalSize:2}]});assert.equal(r.calls.length,2);assert(r.result.results.every(x=>x.status==='verified'));
 const drift=structuredClone(row);drift.variations[2].originalPrice=23;r=await run({A:39,B:40},{phase:'verify',p:{...product,...item},listing:[{rows:[drift],totalPage:1,totalSize:1}]});assert.equal(r.result.results[0].status,'verification_mismatch');assert.equal(r.result.results[0].preserved,false);
 updated.variationEditVos[0].originalPrice=42;r=await run({A:39,B:40},{phase:'verify',p:{...product,...item},detail:updated});assert.equal(r.result.results[0].status,'verification_mismatch');
 const dup=structuredClone(base);dup.variationEditVos[1].sellerSku='A';r=await run({A:39},{detail:dup});assert.equal(r.result.results[0].status,'needs_review');
 let n=0;const sr=await vm.runInNewContext('(async()=>{'+searchCode+'})()',{window:{__codexPricingRequestPace:{lastStart:0,interval:0,cooldown:0,tail:Promise.resolve()}},records:[{SKU:'A','调价':30}],allowedShopIds:null,AbortController,setTimeout,clearTimeout,fetch:async()=>{n++;return {status:200,json:async()=>({code:0,data:{page:{totalPage:2,totalSize:2,rows:[{id:n,shopId:1,itemId:String(n),shopName:'s',variations:[{sellerSku:n===1?'A':'AB'}]}]}}})}}});assert.equal(n,2);assert.equal(sr.results[0].total,1);assert.equal(sr.results[0].products[0].id,1);
 console.log('TK queue checks passed: target merge, >=30 boundary, stock preservation, identity, duplicate SKU, multiwarehouse, equal, rejection, unknown, lease, verification, exact search and pagination.');
})().catch(e=>{console.error(e);process.exit(1)});
