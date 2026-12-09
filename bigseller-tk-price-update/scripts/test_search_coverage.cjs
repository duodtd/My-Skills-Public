const fs=require('fs'),vm=require('vm'),assert=require('assert');
const search=fs.readFileSync(__dirname+'/pricing_all_search.js','utf8');
const detail=fs.readFileSync(__dirname+'/pricing_search_detail.js','utf8');
const p={id:2,shopId:1,itemId:'9000000000000000001',site:'TH',currency:'THB',bsStatus:4};
const row={...p,shopName:'test',countVariationNum:2,variations:[{id:11,sellerSku:'VISIBLE',originalPrice:30,stock:2}]};
const full={...p,variationEditVos:[...row.variations,{id:12,sellerSku:'HIDDEN',originalPrice:40,stock:3}]};
async function lookup(rows,scope=null){
 const calls=[];const ctx={window:{__codexPricingRequestPace:{lastStart:0,interval:0,cooldown:0,tail:Promise.resolve()}},records:[{SKU:'HIDDEN','调价':45}],allowedShopIds:scope,AbortController,setTimeout,clearTimeout,fetch:async(url)=>{calls.push(url);return {status:200,json:async()=>({code:0,data:{page:{totalPage:1,totalSize:rows.length,rows}}})};}};
 return {value:await vm.runInNewContext('(async()=>{'+search+'})()',ctx),calls};
}
async function complete(data,http=200){
 const calls=[];const ctx={window:{},candidate:p,AbortController,setTimeout,clearTimeout,fetch:async(url,opts)=>{calls.push({url,opts});return {status:http,json:async()=>({code:0,data})};}};
 return {value:await vm.runInNewContext('(async()=>{'+detail+'})()',ctx),calls};
}
(async()=>{
 let r=await lookup([row]);assert.equal(r.value.results[0].status,'search_incomplete');assert.equal(r.value.results[0].pendingCandidates.length,1);assert.equal(r.calls.length,1);
 r=await lookup([row,{...row,id:3,shopId:2,variations:full.variationEditVos}]);assert.equal(r.value.results[0].total,1);assert.equal(r.value.results[0].pendingCandidates.length,1);
 r=await lookup([row],[2]);assert.equal(r.value.results[0].status,'no_active');assert.equal(r.value.results[0].pendingCandidates.length,0);
 r=await lookup([{...row,countVariationNum:1}]);assert.equal(r.value.results[0].status,'no_active');
 r=await complete(full);assert.equal(r.value.ok,true);assert.deepEqual(Array.from(r.value.product.skus),['VISIBLE','HIDDEN']);assert.equal(r.value.product.listingEndpoint,'getVarStockPrice');assert(!r.calls[0].opts.method);assert.equal(r.calls.length,1);
 r=await complete({...full,shopId:99});assert.equal(r.value.ok,false);
 await assert.rejects(()=>complete(full,401),/GLOBAL_AUTH_FAILURE/);
 console.log('Coverage checks passed: hidden variants, partial-store matches, scope, complete nonmatches, read-only detail and identity/auth failures.');
})().catch(e=>{console.error(e);process.exit(1)});
