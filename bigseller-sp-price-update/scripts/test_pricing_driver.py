"""Offline checkpoint and final-verification selection checks."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import pricing_all as driver

class QueueTests(unittest.TestCase):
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
