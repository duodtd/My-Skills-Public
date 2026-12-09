"""Offline checkpoint and final-verification selection checks."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import pricing_all as driver

class QueueTests(unittest.TestCase):
 def test_hidden_variants_merge_and_reuse_detail_without_submitting(self):
  p={'id':1,'shopId':2,'itemId':'900000000000000001','skus':['VISIBLE'],'listingComplete':False}
  complete={**p,'skus':['VISIBLE','A','B'],'listingComplete':True}
  s={'products':{},'searches':{sku:{'sku':sku,'status':'search_incomplete','products':[],'pendingCandidates':[dict(p)]} for sku in ('A','B')}}
  with patch.object(driver,'call',return_value={'ok':True,'product':complete}) as call,patch.object(driver,'save'):
   driver.resolve_search_candidates(s)
  self.assertEqual(call.call_count,1)
  self.assertEqual(s['products']['2:1']['search_skus'],['A','B'])
  self.assertTrue(all(r['status']=='found' for r in s['searches'].values()))
  self.assertEqual(s['products']['2:1']['status'],'pending')
 def test_incomplete_detail_failure_is_not_no_active(self):
  p={'id':1,'shopId':2,'itemId':'9'}
  s={'products':{},'searches':{'A':{'sku':'A','status':'search_incomplete','products':[],'pendingCandidates':[p]}}}
  with patch.object(driver,'call',return_value={'ok':False,'error':'timeout'}),patch.object(driver,'save'):
   driver.resolve_search_candidates(s)
  self.assertEqual(s['searches']['A']['status'],'search_failed')
  self.assertEqual(s['searches']['A']['pendingCandidates'],[p])
 def test_full_requires_completed_search_coverage(self):
  with self.assertRaisesRegex(RuntimeError,'incomplete variant'):
   driver.full({'records':[{'SKU':'A'}],'searches':{'A':{'status':'search_incomplete'}}})
 def test_checkpoint_retries_transient_file_lock(self):
  original_replace=Path.replace
  attempts=[]
  def replace(path,target):
   attempts.append(target)
   if len(attempts)<3:raise PermissionError('temporary Windows reader')
   return original_replace(path,target)
  with tempfile.TemporaryDirectory() as temp,patch.object(driver,'STATE',Path(temp)/'state.json'),patch.object(Path,'replace',replace),patch.object(driver.time,'sleep'):
   driver.save({'status':'accepted_pending_readback'})
   self.assertEqual(driver.read(driver.STATE),{'status':'accepted_pending_readback'})
   self.assertEqual(len(attempts),3)
 def test_checkpoint_persistent_lock_raises_without_losing_previous_file(self):
  with tempfile.TemporaryDirectory() as temp,patch.object(driver,'STATE',Path(temp)/'state.json'),patch.object(driver.time,'sleep'):
   driver.save({'version':1})
   with patch.object(Path,'replace',side_effect=PermissionError('locked')) as replace:
    with self.assertRaises(PermissionError):driver.save({'version':2})
    self.assertEqual(replace.call_count,20)
   self.assertEqual(driver.read(driver.STATE),{'version':1})
   self.assertEqual(driver.read(driver.STATE.with_suffix('.tmp')),{'version':2})
 def test_listing_equal_requires_all_targets_and_complete_variants(self):
  p={'status':'pending','listingComplete':True,'bsStatus':4,'site':'TH','currency':'THB','listingBefore':[{'id':1,'sku':'A','price':39,'stock':2},{'id':2,'sku':'B','price':50,'stock':3}]}
  s={'records':[{'SKU':'A','调价':39},{'SKU':'B','调价':45}],'products':{'a':p}}
  driver.classify_listing_equals(s);self.assertEqual(p['status'],'pending')
  p['listingBefore'][1]['price']=45;p['listingComplete']=False
  driver.classify_listing_equals(s);self.assertEqual(p['status'],'pending')
  p['listingComplete']=True;driver.classify_listing_equals(s);self.assertEqual(p['status'],'equal')
  self.assertEqual(p['targets'],{'A':39,'B':45})
 def test_changed_input_cannot_reuse_previous_completion(self):
  source={'source':'test.xlsx','source_sha256':'original','scope':{'shop_ids':[2]},'records':[{'SKU':'A','调价':35}]}
  with tempfile.TemporaryDirectory() as temp,patch.object(driver,'B',Path(temp)),patch.object(driver,'STATE',Path(temp)/'all-pricing-state.json'):
   path=Path(temp)/'records.json';path.write_text(driver.json.dumps(source),encoding='utf-8')
   self.assertEqual(len(driver.init()['records']),1)
   self.assertEqual(len(driver.init()['records']),1)
   source['records'][0]['调价']=40;path.write_text(driver.json.dumps(source),encoding='utf-8')
   with self.assertRaises(ValueError):driver.init()
 def test_conflicting_scope_is_rejected(self):
  source={'scope':{'all_shops':True,'shop_ids':[2]},'records':[]}
  with tempfile.TemporaryDirectory() as temp,patch.object(driver,'B',Path(temp)),patch.object(driver,'STATE',Path(temp)/'all-pricing-state.json'):
   (Path(temp)/'records.json').write_text(driver.json.dumps(source),encoding='utf-8')
   with self.assertRaises(ValueError):driver.init()
 def test_final_verification_selection(self):
  accepted={'ok':True,'data':{'data':True}}
  s={'products':{str(i):{'status':status,'response':accepted} for i,status in enumerate(['verified','equal','platform_rejected','accepted_pending_readback','verify_failed','unknown_pending_readback'])}}
  self.assertEqual([p['key'] for p in driver.queue_items(s,'verify')],['3'])
 def test_verification_keeps_evidence_without_resending_search_and_write_payloads(self):
  p={'status':'accepted_pending_readback','id':1,'shopId':2,'itemId':'999999999999999999','before':[{'id':3,'sku':'A','price':30,'stock':2}],'targets':{'A':35},'response':{'ok':True,'data':{'data':True}},'payload':{'unused':'large'},'listingBefore':[{'unused':'large'}]}
  item=driver.queue_items({'products':{'2:1':p}},'verify')[0]
  self.assertEqual(set(item),{'key','id','shopId','itemId','before','targets','response'})
  self.assertEqual(item['before'],p['before'])
  self.assertEqual(item['targets'],p['targets'])
 def test_final_verification_waits_for_remaining_submissions(self):
  for status in ('pending','prepared','submit_in_progress'):
   with self.assertRaises(RuntimeError):driver.queue_items({'products':{'a':{'status':status}}},'verify')
 def test_record_errors_do_not_block_or_retry(self):
  s={'products':{'a':{'status':'prepare_failed','error':'read error'},'b':{'status':'verify_failed','response':{'ok':True,'data':{'data':True}}}}}
  driver.mark_existing_errors(s)
  self.assertEqual(driver.queue_items(s,'verify'),[])
  self.assertEqual(s['products']['a']['disposition'],'skipped_error')
  self.assertEqual(s['products']['a']['skipReason'],'read error')
 def test_lost_launch_response_keeps_recovery_checkpoint(self):
  s={'records':[{'SKU':'A','调价':35}],'products':{'2:1':{'status':'pending','id':1,'shopId':2}}}
  with tempfile.TemporaryDirectory() as temp,patch.object(driver,'STATE',Path(temp)/'state.json'),patch.object(driver,'call',side_effect=RuntimeError('lost connection')) as call:
   with self.assertRaises(RuntimeError):driver.run_queue(s,'process')
   saved=driver.read(driver.STATE)
   self.assertEqual(saved['run_status'],'recovery_required')
   self.assertEqual(saved['active_queue']['keys'],['2:1'])
   self.assertEqual(call.call_count,2) # One launch and one stop; never a second launch.
 def test_events_preserve_payload_for_unknown_submission(self):
  s={'products':{'a':{'status':'pending'}}}
  driver.apply_events(s,[{'key':'a','status':'submit_in_progress','payload':{'id':1}}, {'key':'a','status':'unknown_pending_readback','error':'lost'}])
  self.assertEqual(s['products']['a']['payload'],{'id':1})

if __name__=='__main__':unittest.main()
