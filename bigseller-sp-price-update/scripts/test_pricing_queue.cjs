// Offline only: all HTTP requests use fixtures, with no browser connection.
const fs=require('fs'),assert=require('node:assert/strict');
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const source=fs.readFileSync(__dirname+'/pricing_all_products.js','utf8');
const p={key:'2:1',id:1,shopId:2,status:'pending'};
function details(){return {id:1,shopId:2,currency:'THB',hasVariation:1,discountId:9,purchaseLimit:3,activityEditVoList:[{discountId:9,activityStatus:'ongoing'}],variationDiscountVoList:[{id:11,variationSku:'A',skuId:'a',price:100,salePrice:30},{id:12,variationSku:'B',skuId:'b',price:100,salePrice:40},{id:13,variationSku:'OTHER',skuId:'o',price:100,salePrice:20}]};}
async function run({phase='process',targets={A:35,B:45},product=p,productsOverride=null,readFailures=0,data=details(),reply={code:0,data:true},http=200,networkFail=false,lease=Date.now()+60000,paused=false}={}){
 const calls=[],job={events:[],stop:false,leaseUntil:lease};
 const window={__codexPricingRequestPace:{lastStart:0,interval:0,cooldown:0,tail:Promise.resolve(),limited:false}};
 const fetch=async(path,options)=>{calls.push({path,options});if(path.includes('saveDiscount')){if(networkFail)throw Error('transport lost');return {status:http,ok:http===200,json:async()=>reply};}if(readFailures-->0)throw Error('read failed');return {status:200,ok:true,json:async()=>({code:0,data:{code:0,data}})};};
 const fn=new AsyncFunction('window','document','fetch','products','allTargets','phase','taskQueue','pauseResumeAllowed','finalVerification',source);
 const result=await fn(window,{visibilityState:'hidden'},fetch,productsOverride||[product],targets,phase,job,!paused,true);
 return {result,calls,events:job.events};
}
(async()=>{
 let x=await run();assert.deepEqual(x.calls.map(c=>c.options.method||'GET'),['GET','POST']);
 const payload=JSON.parse(new URLSearchParams(x.calls[1].options.body).get('editVos'));
 assert.deepEqual(payload.variationDiscountVoList,[{id:11,salePrice:35},{id:12,salePrice:45},{id:13,salePrice:20}]);
 assert.equal(payload.purchaseLimit,3);assert.equal(x.result.results[0].status,'accepted_pending_readback');
 assert(x.events.find(e=>e.status==='submit_in_progress'&&e.payload));
 x=await run({targets:{A:30,B:40}});assert.equal(x.calls.length,1);assert.equal(x.result.results[0].status,'equal');
 x=await run({targets:{A:100,B:45}});assert.deepEqual(x.result.results[0].deferredTargets,{A:100});assert.equal(x.result.results[0].payload.variationDiscountVoList[0].salePrice,30);
 x=await run({targets:{A:100,B:101}});assert.equal(x.calls.length,1);assert.equal(x.result.results[0].status,'needs_review');
 x=await run({reply:{code:-1,msg:'variant ratio rejected'}});assert.equal(x.result.results[0].status,'platform_rejected');
 x=await run({reply:{code:-1,msg:'server error'},http:500});assert.equal(x.result.results[0].status,'unknown_pending_readback');
 x=await run({networkFail:true});assert.equal(x.calls.length,2);assert.equal(x.result.results[0].status,'unknown_pending_readback');
 x=await run({lease:0});assert.equal(x.calls.length,0);
 await assert.rejects(run({paused:true}),/USER_REQUEST_PAUSE_NO_REQUEST_SENT/);
 x=await run({phase:'verify',product:{...p,status:'platform_rejected',response:{ok:false,data:{code:-1}}}});assert.equal(x.calls.length,0);assert.equal(x.result.results[0].status,'platform_rejected');
 const prepared=(await run()).result.results[0],changed=details();changed.variationDiscountVoList[0].salePrice=35;changed.variationDiscountVoList[1].salePrice=45;
 x=await run({phase:'verify',data:changed,product:{...p,...prepared}});assert.equal(x.result.results[0].status,'verified');
 x=await run({phase:'verify',product:{...p,...prepared}});assert.equal(x.result.results[0].status,'verification_mismatch');
 x=await run({productsOverride:[{...p,key:'a'},{...p,key:'b'},{...p,key:'c'}],readFailures:2});
 assert.equal(x.result.results.length,3);assert.equal(x.calls.length,4);
 assert.equal(x.result.results.filter(r=>r.disposition==='skipped_error').length,2);
 assert.equal(x.result.results.find(r=>r.key==='c').status,'accepted_pending_readback');
 x=await run({networkFail:true});assert.equal(x.result.results[0].disposition,'skipped_error');assert.equal(x.result.results[0].outcomeUnknown,true);
 console.log('Offline pricing queue checks passed, including continue after two failures; no browser/network access.');
})().catch(e=>{console.error(e);process.exitCode=1;});
