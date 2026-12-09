const fs=require('fs'),assert=require('node:assert/strict');
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const code=fs.readFileSync(__dirname+'/pricing_all_search.js','utf8');
async function run(allowedShopIds,failed=false){
 const calls=[];const fetch=async(path,options)=>{
  const b=JSON.parse(options.body);calls.push(b);
  if(failed)return {status:200,json:async()=>({code:-1,msg:'invalid query'})};
  const shopId=b.pageNo===1?2:3;
  return {status:200,json:async()=>({code:0,data:{page:{totalPage:2,totalSize:2,rows:[{id:10+shopId,shopId,shopName:'shop'+shopId,variations:[{variationSku:b.searchContent}]}]}}})};
 };
 const window={__codexPricingRequestPace:{lastStart:0,interval:0,cooldown:0,tail:Promise.resolve(),limited:false}};
 return {result:await new AsyncFunction('window','fetch','records','allowedShopIds',code)(window,fetch,[{SKU:'A','调价':35},{SKU:'B','调价':40}],allowedShopIds),calls};
}
(async()=>{
 let x=await run([2]);assert.equal(x.calls.length,4);assert(x.result.results.every(r=>r.total===1&&r.totalAllShops===2&&r.products[0].shopId===2));
 x=await run(null);assert(x.result.results.every(r=>r.total===2));
 x=await run([99]);assert(x.result.results.every(r=>r.status==='no_active'&&r.totalAllShops===2));
 x=await run([2],true);assert.equal(x.result.results.length,2);assert(x.result.results.every(r=>r.status==='search_failed'&&r.disposition==='skipped_error'));
 console.log('Offline search pagination, scope, and failure continuation passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
