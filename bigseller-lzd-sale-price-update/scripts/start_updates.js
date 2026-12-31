() => {
  const b=window.__lzdSaleJob;
  if(!b.backedUp || !['prepared','update-paused'].includes(b.phase)) throw Error('No backed-up prepared plan');
  if(b.running) throw Error('Already running');
  if(b.skipLimited===false)throw Error('Use explicit backed-up retry rounds');
  if(!b.input?.sha256)throw Error('Source hash required');
  b.skipLimited=true;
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
    for(const u of Object.values(b.updates))if(u.status==='rate-limited')u.status='rate-limited-skipped';
    b.queue=b.plan.filter(p=>!b.updates[p.id]).map(p=>p.id);
  }
  b.phase='updating';b.running=true;b.stop=false;b.inflight=[];b.startedAt=b.startedAt||new Date().toISOString();
  b.rateMs=Math.max(1500,b.rateMs||0);b.shopNext=b.shopNext||{};b.shopGap=b.shopGap||{};b.nextSend=Math.max(Date.now(),b.nextSend||0);
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  b.jobId=b.jobId||new Date().toISOString();
  b.checkpointKey='codex:lzdSale:'+b.input.sha256+':'+b.jobId;
  const persist=()=>{
    try{
      localStorage.setItem(b.checkpointKey,JSON.stringify({version:1,jobId:b.jobId,sha256:b.input.sha256,phase:b.phase,updates:b.updates,events:b.events,queue:b.queue,inflight:b.inflight,shopNext:b.shopNext,shopGap:b.shopGap,rateMs:b.rateMs,nextSend:b.nextSend,lastShopId:b.lastShopId,retryBefore:b.retryBefore,retryHistory:b.retryHistory,at:new Date().toISOString()}));
      b.persistenceError=null;return true;
    }catch(e){b.persistenceError=String(e);b.stop=true;b.stopReason='Checkpoint could not be saved';return false;}
  };
  const send=async(p)=>{
    const previous=b.updates[p.id];
    const attempts=(b.updates[p.id]?.attempts||0)+1;
    b.updates[p.id]={status:'inflight',attempts,time:new Date().toISOString()};
    if(!persist()){if(previous)b.updates[p.id]=previous;else delete b.updates[p.id];b.queue.unshift(p.id);return;}
    try {
      const pure=p.method==='sale_only';
      const r=await fetch(pure?'/api/v1/product/listing/lazada/batchEditSpecialPrice.json':'/api/v1/product/listing/lazada/updateStockAndPrice.json',{
        method:'POST',headers:{'Content-Type':pure?'application/x-www-form-urlencoded;charset=UTF-8':'application/json'},
        body:pure?new URLSearchParams({platform:'lazada',editVos:JSON.stringify(p.payload)}).toString():JSON.stringify(p.payload),signal:AbortSignal.timeout(25000)
      });
      if(r.status===401||r.status===403){b.stop=true;b.stopReason='Session or access requires attention';}
      const body=await r.text();let j;
      try{j=JSON.parse(body);}catch(e){
        if(![429,401,403].includes(r.status))throw Error('Unparseable response HTTP '+r.status);
        j={code:-1,msg:body.slice(0,2000),httpStatus:r.status};
      }
      const retryHeader=r.headers?.get('Retry-After');
      const retryDelay=retryHeader?(Number.isFinite(Number(retryHeader))?Number(retryHeader)*1000:Math.max(0,Date.parse(retryHeader)-Date.now())||0):0;
      const limited=r.status===429||/frequen|E0901|exceeds the limit|too many|频繁/i.test(JSON.stringify(j));
      const ok=r.ok && j.code===0 && (pure?j.data?.code===0:j.data===true);
      b.updates[p.id]={status:ok?'submitted':limited?'rate-limited-skipped':'failed',attempts,result:j,time:new Date().toISOString()};
      if(limited){
        b.shopGap[p.shopId]=Math.max(b.shopGap[p.shopId]||0,15000);
        b.shopNext[p.shopId]=Math.max(b.shopNext[p.shopId]||0,Date.now()+Math.max(retryDelay,Math.min(120000,30000*attempts)));
        if(!/requestID/i.test(JSON.stringify(j))){b.rateMs=Math.max(b.rateMs,Math.min(3000,Math.ceil(b.rateMs*1.3)));b.nextSend=Math.max(b.nextSend,Date.now()+Math.max(20000,retryDelay));}
        b.events.push({id:p.id,type:'rate',time:new Date().toISOString(),rateMs:b.rateMs});
      }
      if(r.status===401||r.status===403){b.stop=true;b.stopReason='Session or access requires attention';}
    }catch(e){b.updates[p.id]={status:'uncertain',attempts,error:String(e),time:new Date().toISOString()};}finally{persist();}
  };
  b.promise=(async()=>{
    const shopQueues=new Map();
    for(const id of b.queue){const key=String(plans.get(id).shopId);if(!shopQueues.has(key))shopQueues.set(key,[]);shopQueues.get(key).push(id);}
    const shops=[...shopQueues.keys()];
    let cursor=Math.max(0,(shops.indexOf(String(b.lastShopId))+1)%Math.max(1,shops.length));
    try {
      if(!persist())return;
      while(b.queue.length&&!b.stop){
        let selected=-1,soon=Infinity;
        for(let n=0;n<shops.length;n++){
          const i=(cursor+n)%shops.length,key=shops[i];
          if(!shopQueues.get(key).length)continue;
          const at=Math.max(b.shopNext[key]||0,b.nextSend);
          if(at<=Date.now()){selected=i;break;}
          soon=Math.min(soon,at);
        }
        if(selected<0){if(!Number.isFinite(soon))throw Error('Queue mismatch');await pause(Math.min(Math.max(1,soon-Date.now()),1000));continue;}
        const key=shops[selected],id=shopQueues.get(key).shift(),p=plans.get(id);
        b.queue.splice(b.queue.indexOf(id),1);cursor=(selected+1)%shops.length;b.lastShopId=key;
        b.nextSend=Date.now()+b.rateMs;b.shopNext[key]=Date.now()+Math.max(10000,b.shopGap[key]||0);b.inflight=[id];
        await send(p);
        b.inflight=[];b.nextSend=Math.max(b.nextSend,Date.now()+500);
        if(!persist())break;
      }
    }catch(e){b.stop=true;b.error=String(e);}
    finally{b.running=false;b.phase=b.stop?'update-paused':'update-complete';b.completedAt=new Date().toISOString();if(!persist())b.phase='update-paused';}
  })();
  return {started:true,pending:b.queue.length,globalGapMs:b.rateMs,minimumShopGapMs:10000,checkpointKey:b.checkpointKey};
}
