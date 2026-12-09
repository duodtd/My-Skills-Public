import json,sys,pathlib,csv,os
root=pathlib.Path(os.environ.get('BIGSELLER_REPRICE_WORKSPACE',pathlib.Path.cwd())).resolve()
source=pathlib.Path(sys.argv[1]);s=source.read_text(encoding='utf-8-sig')
if s.startswith('[UNTRUSTED_PAGE_CONTENT'):s=s[s.index('{'):s.rindex('}')+1]
j=json.loads(s)
if 'value' in j and 'page' in j:j=j['value']
def inventory_path(value,path='$'):
    if isinstance(value,dict):
        for key,item in value.items():
            current=f'{path}.{key}'
            if 'stock' in str(key).lower() or 'inventory' in str(key).lower(): return current
            found=inventory_path(item,current)
            if found:return found
    elif isinstance(value,list):
        for index,item in enumerate(value):
            found=inventory_path(item,f'{path}[{index}]')
            if found:return found
    return None
forbidden=inventory_path(j)
if forbidden:raise ValueError(f'Inventory field is forbidden in checkpoint input: {forbidden}')
(root/'work').mkdir(parents=True,exist_ok=True)
(root/'outputs').mkdir(parents=True,exist_ok=True)
folder=root/'work'/'checkpoints';folder.mkdir(exist_ok=True)
for rec in j.get('records',[]):
    dest=folder/(f"{rec['batchId']}.json" if rec.get('batchId') else f"row-{int(rec['row'])}.json")
    temp=dest.with_suffix('.tmp');temp.write_text(json.dumps(rec,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,dest)
    assert json.loads(dest.read_text(encoding='utf-8'))==rec
records=[json.loads(p.read_text(encoding='utf-8')) for p in folder.glob('*.json')]
records.sort(key=lambda r:r['row'])
def display_status(p):
    state=p.get('status','prepare')
    if p.get('verification')=='failed': return '核验失败，已跳过'
    if p.get('originalStatus')=='unknown' or p.get('promotionStatus')=='unknown': return '结果未确认，已跳过'
    if state not in ['verified','verified_with_original_warning'] and any('AbortError' in str(p.get(k,'')) for k in ['originalError','promotionError','restoreError']): return '结果未确认，已跳过'
    return {'verified':'成功并核验相符','verified_with_original_warning':'回读相符，原价接口有异常','prepare_failed':'读取或匹配失败，已跳过','submitted':'已提交，等待核验' if p.get('verificationExpected') else '促销价未完成，已跳过','original_failed':'原价未完成','original_failed_restored':'原价未完成，原促销价已恢复','verification_mismatch':'回读不符','unknown':'结果未确认，已跳过','prepared':'已备份，待处理','processing':'处理中','no_remaining_exact_targets':'无剩余精确目标','prepare':'准备中'}.get(state,state)
def reasons_for(p):
    reasons=[str(p[k]) for k in ['error','originalError','promotionError','restoreError','verifyError'] if p.get(k)]
    if p.get('promotionStatus') not in ['accepted_pending_readback','restored_pending_readback','previously_verified']:
        for a in p.get('attempts',[]):
            msg=(a.get('response') or {}).get('body',{}).get('msg') or a.get('reason')
            if msg: reasons.append(str(a.get('activity',a.get('discountId','')))+': '+str(msg))
            for field in ['clearFailedEntry','editExistingRetry']:
                sub=(a.get(field) or {}).get('response') or {}
                msg=sub.get('body',{}).get('msg')
                if msg: reasons.append(field+': '+str(msg))
    return ' | '.join(dict.fromkeys(reasons))
with (root/'outputs'/'调价前变种价格备份.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['表格行','目标SKU','店铺','产品ID','变种ID','变种SKU','原价','促销价','折扣活动ID','备份时间'])
    for r in records:
        for p in r.get('products',[]):
            target_skus=';'.join(t['sku'] for t in p.get('targets',[])) or r['sku']
            for v in p.get('before',{}).get('variants',[]):w.writerow([r['row'],target_skus,p['shopName'],p['itemId'],v['skuId'],v['sku'],v['originalPrice'],v['salePrice'],p['before'].get('discountId'),p.get('backupAt')])
with (root/'outputs'/'调价进度.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['表格行','SKU','店铺','产品ID','目标原价','目标促销价','状态','原价状态','促销价状态','核验','原因'])
    for r in records:
        if not r['products']:w.writerow([r['row'],r['sku'],'','',r['originalPrice'],r['salePrice'],r['status']])
        for p in r['products']:
            for t in (p.get('targets',[]) if r.get('batchId') else [r]):w.writerow([t['row'],t['sku'],p['shopName'],p['itemId'],t['originalPrice'],t['salePrice'],display_status(p),p.get('originalStatus'),p.get('promotionStatus'),p.get('verification'),'' if p.get('status')=='verified' else reasons_for(p)])
with (root/'outputs'/'活动移除失败明细.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['批次或SKU','店铺','SKU','产品ID','失败原因'])
    for r in records:
        for failure in r.get('priorRemovalReport',{}).get('failures',[]):w.writerow([r['sku'],failure.get('shopName',''),failure.get('sku',''),failure.get('itemId',''),failure['reason']])
        for reason in ((((r.get('remove') or {}).get('progress') or {}).get('body',{}).get('data') or {}).get('data') or []):
            p=next((p for p in r['products'] if str(reason).startswith(str(p['itemId'])+' ')),{})
            w.writerow([r['sku'],p.get('shopName',''),';'.join(t['sku'] for t in p.get('targets',[])) or (r['sku'] if not r.get('batchId') else ''),p.get('itemId',''),reason])
with (root/'outputs'/'调价异常清单.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['表格行','SKU','店铺','产品ID','步骤','状态','原因'])
    for r in records:
        if r.get('status') not in ['complete','submitted_pending_verification']: continue
        for p in r['products']:
            if p.get('status') in ['verified','no_remaining_exact_targets']: continue
            if r.get('status')=='submitted_pending_verification' and p.get('status')=='submitted' and p.get('verificationExpected') and p.get('originalStatus') in ['accepted','equal']: continue
            step='核验' if p.get('verification') in ['mismatch','failed'] else '原价' if p.get('originalStatus') in ['rejected','prepare_failed','unknown','readback_after_partial_error'] else '读取备份' if p.get('status')=='prepare_failed' else '促销价'
            for t in (p.get('targets',[]) if r.get('batchId') else [r]):w.writerow([t['row'],t['sku'],p['shopName'],p['itemId'],step,display_status(p),reasons_for(p)])
sku_set={t['sku'] for r in records for p in r['products'] for t in (p.get('targets',[]) if r.get('batchId') else [r])}
summary={'cursor':j.get('cursor'),'batch':(j.get('records') or [{}])[-1].get('batchId'),'phase':j.get('phase'),'done':j.get('done'),'error':j.get('error'),'pendingBackup':j.get('pendingBackup'),'skus':len(sku_set),'products':sum(len(r['products']) for r in records),'verified':sum(p.get('status')=='verified' for r in records for p in r['products']),'warnings':sum(p.get('status')=='verified_with_original_warning' for r in records for p in r['products'])}
current=(j.get('records') or [{}])[-1]
summary['submittedPendingVerification']=sum(bool(p.get('verificationExpected')) and p.get('status') not in ['verified','verified_with_original_warning','original_failed_restored','verification_mismatch'] and p.get('verification')!='failed' for r in records for p in r['products'])
summary['batchProgress']={s:sum(p.get('status','unread')==s for p in current.get('products',[])) for s in sorted({p.get('status','unread') for p in current.get('products',[])})}
status_temp=root/'work'/'latest-status.tmp'
status_temp.write_text(json.dumps(summary,ensure_ascii=False),encoding='utf-8');os.replace(status_temp,root/'work'/'latest-status.json')
print(json.dumps(summary,ensure_ascii=False))
