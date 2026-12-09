import json,sys,subprocess,time,uuid,os,argparse,math,collections
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
SCRIPTS=Path(__file__).resolve().parent
B=Path.cwd()/'work'/'pricing'
STATE=B/'all-pricing-state.json'
PAGE=None
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def save(s):
 t=STATE.with_suffix('.tmp');t.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
 # Windows readers can briefly prevent replacement. Retry only the local checkpoint.
 for attempt in range(20):
  try:t.replace(STATE);return
  except PermissionError:
   if attempt==19:raise
   time.sleep(0.1)
def call(code):
 token=uuid.uuid4().hex;p=B/('neo-call-'+token+'.json');out=B/('neo-result-'+token+'.json')
 sdk='const pages=await browser.pages.list();const p=pages.find(p=>p.pageId==='+str(PAGE)+'&&p.ownership==="mine"&&p.url.startsWith("https://www.bigseller.pro/web/listing/tiktok/"));if(!p)throw Error("OWNED_TK_PAGE_MISSING");return await browser.page(p.pageId).evaluate('+json.dumps(code,ensure_ascii=False)+');'
 p.write_text(json.dumps({'name':'run','arguments':{'code':sdk,'timeout':30000}},ensure_ascii=False),encoding='utf-8')
 try:
  r=subprocess.run([sys.executable,str(SCRIPTS/'neo_mcp.py'),'tools/call',str(p)],capture_output=True,encoding='utf-8',env={**os.environ,'BIGSELLER_PRICING_WORK_DIR':str(B),'BIGSELLER_PRICING_RESULT':str(out)})
  if r.returncode:raise RuntimeError(r.stderr or r.stdout)
  raw=read(out);s=raw['result'].get('structuredContent')
  if not s or not s.get('ok'):raise RuntimeError(str(s or raw))
  v=s['value']
  if v.get('writtenToFile'):
   t=Path(v['path']).read_text(encoding='utf-8');return json.loads(t[t.index('\n')+1:t.rindex('\n[END_')])
  return v['value']
 finally:
  p.unlink(missing_ok=True);out.unlink(missing_ok=True)
def init():
 source=read(B/'records.json')
 source.setdefault('excluded',[])
 if STATE.exists():
  saved=read(STATE)
  if any(saved.get(k)!=source.get(k) for k in ('source','source_sha256','scope','records','excluded')):raise ValueError('Source or scope changed; use a new batch directory')
  return saved
 records=source['records'];scope=source.get('scope')
 if not scope or not (scope.get('all_shops') is True or scope.get('shop_ids')):raise ValueError('Provide authorized shop scope')
 if scope.get('all_shops') and scope.get('shop_ids'):raise ValueError('Choose all shops OR explicit shop IDs')
 if scope.get('shop_ids') and any(type(x) is not int or x<=0 for x in scope['shop_ids']):raise ValueError('Shop IDs must be positive integers')
 seen=set()
 for r in records:
  sku=r.get('SKU');price=r.get('调价')
  if not isinstance(sku,str) or not sku.strip() or sku in seen:raise ValueError('Blank or duplicate SKU in records.json')
  if isinstance(price,bool) or not isinstance(price,(int,float)) or not math.isfinite(price) or price<30:raise ValueError('Invalid or below-30 target price in records.json')
  seen.add(sku)
 s={'records':records,'source':source.get('source'),'source_sha256':source.get('source_sha256'),'excluded':source.get('excluded',[]),'scope':scope,'prior_completed_skus':[],'searches':{},'products':{},'run_status':'ready'}
 save(s);return s

def add_search_products(s,r):
 for p in r.get('products',[]):
  key=str(p['shopId'])+':'+str(p['id'])
  if key not in s['products']:s['products'][key]={**p,'status':'pending','search_skus':[]}
  if r['sku'] not in s['products'][key]['search_skus']:s['products'][key]['search_skus'].append(r['sku'])

def resolve_search_candidates(s):
 cache=s.setdefault('search_detail_cache',{})
 for r in s['searches'].values():
  if r['status']!='search_incomplete':continue
  errors=[]
  for p in list(r.get('pendingCandidates',[])):
   key=str(p['shopId'])+':'+str(p['id'])+':'+str(p['itemId'])
   if key not in cache:
    cache[key]=call('const candidate='+json.dumps(p,ensure_ascii=False)+';\n'+(SCRIPTS/'pricing_search_detail.js').read_text(encoding='utf-8'))
   result=cache[key]
   if not result['ok']:errors.append({'productId':p['id'],'shopId':p['shopId'],'error':result['error']})
   else:
    complete=result['product']
    if r['sku'] in complete['skus'] and not any(x['id']==p['id'] and x['shopId']==p['shopId'] for x in r['products']):r['products'].append(complete)
    r['pendingCandidates'].remove(p)
   add_search_products(s,r);save(s)
  r['total']=len(r['products']);r['coverageErrors']=errors
  r['status']='search_failed' if errors else 'found' if r['products'] else 'no_active'
  if errors:r['error']='Incomplete variant coverage: '+json.dumps(errors,ensure_ascii=False)
  r['coverageVerified']=not errors
  save(s)

def search(s):
 last_log=0
 while True:
  resolve_search_candidates(s)
  todo=[r for r in s['records'] if r['SKU'] not in s['searches']]
  if not todo:return
  scope=s['scope'];allowed=None if scope.get('all_shops') else scope['shop_ids']
  try:result=call('const allowedShopIds='+json.dumps(allowed)+';const records='+json.dumps(todo[:3],ensure_ascii=False)+';\n'+(SCRIPTS/'pricing_all_search.js').read_text(encoding='utf-8'))
  except Exception:
   save(s);raise # A whole Neo call failure is a connection/transport problem, not proof of no-active SKU.
  for r in result['results']:
   s['searches'][r['sku']]=r
   add_search_products(s,r)
  save(s)
  if not result['results']:raise RuntimeError('Search made no progress')
  if time.monotonic()-last_log>=60 or len(s['searches'])==len(s['records']):
   print(json.dumps({'phase':'search','searched':len(s['searches']),'total':len(s['records']),'no_active':sum(r['status']=='no_active' for r in s['searches'].values()),'unique_products':len(s['products'])},ensure_ascii=False),flush=True);last_log=time.monotonic()
  if result.get('limited'):time.sleep(30)

def classify_listing_equals(s):
 targets={r['SKU']:r['调价'] for r in s['records']}
 for p in s['products'].values():
  if p['status']!='pending' or not p.get('listingComplete') or p.get('bsStatus')!=4 or p.get('site')!='TH' or p.get('currency')!='THB':continue
  before=p.get('listingBefore',[])
  if not before or len(set(v['id'] for v in before))!=len(before):continue
  if any(type(v.get('id')) is not int or type(v.get('price')) not in (int,float) or not math.isfinite(v['price']) or type(v.get('stock')) not in (int,float) or not math.isfinite(v['stock']) for v in before):continue
  matched=[v for v in before if v['sku'] in targets]
  if not matched or any(sum(x['sku']==v['sku'] for x in before)!=1 or targets[v['sku']]<30 or v['price']!=targets[v['sku']] for v in matched):continue
  p.update(status='equal',before=before,targets={v['sku']:targets[v['sku']] for v in matched},changes=[],validation=[],equalEvidence={'endpoint':p.get('listingEndpoint','pageList.json'),'code':0,'fullVariationCount':len(before),'readAt':p.get('listingReadAt')})
def is_accepted(p):
 r=p.get('response') or {}
 return r.get('ok') is True and (r.get('data') or {}).get('data') is True

def verify_ready(s):
 unfinished={'pending','prepared','processing_in_progress','prepare_in_progress','submit_in_progress'}
 if any(p['status'] in unfinished for p in s['products'].values()):
  raise RuntimeError('Finish remaining reads/submissions before final verification')

def queue_items(s,phase):
 if phase=='process':return [{'key':k,**p} for k,p in s['products'].items() if p['status'] in ('pending','prepared')]
 verify_ready(s)
 fields=('id','shopId','itemId','before','targets','response')
 return [{'key':k,**{f:p[f] for f in fields if f in p}} for k,p in s['products'].items() if p['status']=='accepted_pending_readback' and p.get('disposition')!='skipped_error' and is_accepted(p)]

def mark_existing_errors(s):
 errors={'prepare_failed','verify_failed','platform_rejected','verification_mismatch','unknown_pending_readback','platform_result_unknown','needs_review','needs_single_variant_review','no_exact_match','rejected_pending_readback'}
 for p in s['products'].values():
  if p['status'] in errors:
   p['disposition']='skipped_error'
   p['skipReason']=p.get('error') or (p.get('response') or {}).get('data',{}).get('msg') or ';'.join(p.get('validation',[])) or p['status']
   if p['status'] in ('unknown_pending_readback','platform_result_unknown'):p['outcomeUnknown']=True

def apply_events(s,events):
 for event in events:
  r=dict(event);key=r.pop('key');s['products'][key].update(r)

def run_queue(s,phase):
 todo=queue_items(s,phase)
 if not todo:return
 run_id=uuid.uuid4().hex
 targets={r['SKU']:r['调价'] for r in s['records']}
 options=read(B/'execution-options.json') if (B/'execution-options.json').exists() else {}
 body='const executionOptions='+json.dumps(options)+';const pauseResumeAllowed=true;const finalVerification=true;const products='+json.dumps(todo,ensure_ascii=False)+';const allTargets='+json.dumps(targets,ensure_ascii=False)+';const phase='+json.dumps(phase)+';const taskQueue=window.__codexPricingQueueV2;\n'+(SCRIPTS/'pricing_all_products.js').read_text(encoding='utf-8')
 # Persist intent before launch: a lost launch response must never cause a second queue.
 s['run_status']='recovery_required';s['active_queue']={'id':run_id,'phase':phase,'keys':[p['key'] for p in todo],'cursor':0};save(s)
 launch='''const old=window.__codexPricingQueueV2;
 if(old&&!old.done)throw Error('EXISTING_QUEUE_REQUIRES_RECONCILIATION');
 const j=window.__codexPricingQueueV2={id:RUN_ID,events:[],completed:0,done:false,stop:false,leaseUntil:Date.now()+45000};
 j.promise=(async()=>{BODY\n})().then(r=>{j.result={limited:r.limited};j.done=true;}).catch(e=>{j.error=String(e);j.done=true;});
 return {id:j.id,started:true};'''.replace('RUN_ID',json.dumps(run_id)).replace('BODY',body)
 cursor=0;last_log=0
 try:
  started=call(launch)
  if started.get('id')!=run_id or not started.get('started'):raise RuntimeError('Queue launch not confirmed')
  s['run_status']='running';save(s)
  while True:
   # Short MCP calls drain the persistent browser journal; no long evaluate wait.
   snapshot=call('const j=window.__codexPricingQueueV2;if(!j||j.id!=='+json.dumps(run_id)+')throw Error("QUEUE_MISSING_RECONCILE_NO_RETRY");j.leaseUntil=Date.now()+45000;return {events:j.events.slice('+str(cursor)+'),cursor:j.events.length,done:j.done,completed:j.completed,limited:j.result?.limited,error:j.error,stopped:j.stop};')
   apply_events(s,snapshot['events']);cursor=snapshot['cursor'];s['active_queue']['cursor']=cursor;save(s)
   if time.monotonic()-last_log>=60 or snapshot['done']:
    print(json.dumps({'phase':phase,'completed':snapshot['completed'],'total':len(todo),'done':snapshot['done'],'statuses':dict(collections.Counter(p['status'] for p in s['products'].values()))},ensure_ascii=False),flush=True);last_log=time.monotonic()
   if snapshot['done']:
    if snapshot.get('limited') or snapshot.get('error') or snapshot['completed']!=len(todo):raise RuntimeError('QUEUE_STOPPED_RECONCILE: '+str({k:v for k,v in snapshot.items() if k!='events'}))
    s['last_queue']=s.pop('active_queue');s['run_status']='submissions_processed' if phase=='process' else 'final_verification_processed';save(s);return
   time.sleep(10)
 except BaseException:
  # Stop new requests on communication failure. If unreachable, the 45s lease expires.
  try:
   tail=call('const j=window.__codexPricingQueueV2;if(!j||j.id!=='+json.dumps(run_id)+')return {events:[]};j.stop=true;return {events:j.events.slice('+str(cursor)+')};')
   apply_events(s,tail['events'])
  except Exception:pass
  s['run_status']='recovery_required';save(s);raise

def full(s):
 if len(s['searches'])!=len(s['records']):raise RuntimeError('Complete search before full processing')
 if any(r['status']=='search_incomplete' for r in s['searches'].values()):raise RuntimeError('Resolve incomplete variant searches before processing')
 classify_listing_equals(s)
 mark_existing_errors(s);save(s)
 run_queue(s,'process')
 run_queue(s,'verify')
 s['run_status']='completed_with_authorized_skips';save(s)

if __name__=='__main__':
 parser=argparse.ArgumentParser(description='BigSeller Neo pricing queue; use only within current user authorization')
 parser.add_argument('mode',choices=['init','search','full','verify','stop'])
 parser.add_argument('--work-dir',required=True,type=Path)
 parser.add_argument('--page',type=int)
 parser.add_argument('--resume',action='store_true')
 args=parser.parse_args();B=args.work_dir.resolve();B.mkdir(parents=True,exist_ok=True);STATE=B/'all-pricing-state.json';PAGE=args.page
 if args.mode=='init':
  s=init();print(json.dumps({'records':len(s['records']),'status':s['run_status']}));sys.exit(0)
 if PAGE is None:raise SystemExit('Current task-owned --page ID is required')
 s=init()
 if args.mode=='stop':
  active=s.get('active_queue')
  if not active:raise SystemExit('No active queue recorded')
  print(call('const j=window.__codexPricingQueueV2;if(!j||j.id!=='+json.dumps(active['id'])+')throw Error("QUEUE_MISSING");j.stop=true;return {id:j.id,done:j.done,completed:j.completed};'));sys.exit(0)
 if not args.resume:raise SystemExit('No browser request sent: --resume requires current user authorization')
 if s.get('active_queue') or s.get('run_status') in ('running','recovery_required'):raise SystemExit('Reconcile saved/browser queue before restarting; no browser request sent')
 page=call('return {url:location.href};')
 if not page.get('url','').startswith('https://www.bigseller.pro/web/listing/tiktok/'):raise SystemExit('Open authenticated TikTok online listing in the task-owned Neo page first')
 if args.mode=='search':search(s)
 elif args.mode=='verify':mark_existing_errors(s);save(s);run_queue(s,'verify')
 elif args.mode=='full':full(s)
