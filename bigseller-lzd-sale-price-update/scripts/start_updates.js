() => {
  const b=window.__lzdSaleJob;
  if(!b.backedUp || !['prepared','update-paused'].includes(b.phase)) throw Error('No backed-up prepared plan');
  if(b.running) throw Error('Already running');
  b.skipLimited=b.skipLimited!==false;
  const plans=new Map(b.plan.map(p=>[p.id,p]));
  if(b.retryOnceIds){
    if(!b.retryOnceAuthorized || !b.skipLimited)throw Error('One-pass retry must be authorized and skip further limits');
    const ids=new Set(b.retryOnceIds.map(String));
    b.queue=b.plan.filter(p=>ids.has(String(p.id)) && b.updates[p.id]?.status==='rate-limited-skipped').map(p=>p.id);
    if(b.queue.length!==ids.size)throw Error('Retry set contains an ineligible item');
    if(b.retryBefore){
      b.retryHistory=b.retryHistory||[];
      b.retryHistory.push({before:JSON.parse(JSON.stringify(b.retryBefore)),after:JSON.parse(JSON.stringify(Object.fromEntries(Object.keys(b.retryBefore).map(id=>[id,b.updates[id]])))),completedAt:b.completedAt,verifiedAt:b.verifiedAt});
    }
    b.retryBefore=Object.fromEntries(b.queue.map(id=>[id,JSON.parse(JSON.stringify(b.updates[id]))]));
    b.retryOnceIds=null;b.retryOnceAuthorized=false;
  }else{
    if(b.skipLimited)for(const u of Object.values(b.updates))if(u.status==='rate-limited')u.status='rate-limited-skipped';
    b.queue=b.plan.filter(p=>!b.updates[p.id] || (!b.skipLimited && b.updates[p.id].status==='rate-limited'&&b.updates[p.id].attempts<4)).map(p=>p.id);
  }
  b.phase='updating';b.running=true;b.stop=false;b.inflight=[];b.startedAt=b.startedAt||new Date().toISOString();
  b.rateMs=b.rateMs||1500;b.shopNext=b.shopNext||{};b.shopGap=b.shopGap||{};b.nextSend=Math.max(Date.now(),b.nextSend||0);
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  const send=async(p)=>{
    const attempts=(b.updates[p.id]?.attempts||0)+1;
    b.updates[p.id]={status:'inflight',attempts,time:new Date().toISOString()};
    try {
      const pure=p.method==='sale_only';
      const r=await fetch(pure?'/api/v1/product/listing/lazada/batchEditSpecialPrice.json':'/api/v1/product/listing/lazada/updateStockAndPrice.json',{
        method:'POST',headers:{'Content-Type':pure?'application/x-www-form-urlencoded;charset=UTF-8':'application/json'},
        body:pure?new URLSearchParams({platform:'lazada',editVos:JSON.stringify(p.payload)}).toString():JSON.stringify(p.payload),signal:AbortSignal.timeout(25000)
      });
      const j=await r.json();
      const limited=r.status===429||/frequen|E0901|exceeds the limit|too many|频繁/i.test(JSON.stringify(j));
      const ok=r.ok && j.code===0 && (pure?j.data?.code===0:j.data===true);
      b.updates[p.id]={status:ok?'submitted':limited?(b.skipLimited?'rate-limited-skipped':'rate-limited'):'failed',attempts,result:j,time:new Date().toISOString()};
      if(limited){
        b.shopGap[p.shopId]=Math.max(b.shopGap[p.shopId]||0,15000);
        if(!b.skipLimited)b.rateMs=Math.max(b.rateMs,Math.min(2500,b.rateMs+100));
        b.shopNext[p.shopId]=Math.max(b.shopNext[p.shopId]||0,Date.now()+Math.min(120000,30000*attempts));
        if(!/requestID/i.test(JSON.stringify(j))){b.rateMs=Math.max(b.rateMs,Math.min(3000,Math.ceil(b.rateMs*1.3)));b.nextSend=Math.max(b.nextSend,Date.now()+20000);}
        b.events.push({id:p.id,type:'rate',time:new Date().toISOString(),rateMs:b.rateMs});
        if(!b.skipLimited&&attempts<4)b.queue.push(p.id);
      }
      if(r.status===401||r.status===403){b.stop=true;b.stopReason='Session or access requires attention';}
    }catch(e){b.updates[p.id]={status:'uncertain',attempts,error:String(e),time:new Date().toISOString()};}
  };
  b.promise=(async()=>{
    const active=new Set();
    try {
      while(b.queue.length&&!b.stop){
        if(active.size>=1){await Promise.race(active);continue;}
        let idx=0,soon=Infinity;
        for(let i=0;i<b.queue.length;i++){const at=b.shopNext[plans.get(b.queue[i]).shopId]||0;if(at<soon){soon=at;idx=i;}}
        const delay=Math.max(0,soon-Date.now(),b.nextSend-Date.now());
        if(delay>0){await pause(Math.min(delay,1000));continue;}
        const id=b.queue.splice(idx,1)[0],p=plans.get(id);
        b.nextSend=Date.now()+b.rateMs;b.shopNext[p.shopId]=Date.now()+(b.shopGap[p.shopId]||10000);b.inflight.push(id);
        const task=send(p).finally(()=>{active.delete(task);b.inflight=b.inflight.filter(x=>x!==id);b.nextSend=Math.max(b.nextSend,Date.now()+500);});active.add(task);
      }
      await Promise.all(active);b.phase=b.stop?'update-paused':'update-complete';b.completedAt=new Date().toISOString();
    }catch(e){b.phase='update-paused';b.error=String(e);}finally{b.running=false;}
  })();
  return {started:true,pending:b.queue.length,globalGapMs:b.rateMs,shopGapMs:10000};
}
