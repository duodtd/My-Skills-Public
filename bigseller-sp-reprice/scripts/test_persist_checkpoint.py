import csv,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path

SCRIPT=Path(__file__).with_name('persist-checkpoint.py')

class PersistCheckpointTests(unittest.TestCase):
    def run_script(self,payload,workspace):
        source=Path(workspace)/'input.json'
        source.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        env=os.environ.copy();env['BIGSELLER_REPRICE_WORKSPACE']=workspace
        return subprocess.run([sys.executable,'-B','-X','utf8',str(SCRIPT),str(source)],env=env,capture_output=True,text=True,encoding='utf-8')

    def test_fresh_workspace_outputs_and_summary(self):
        product={'status':'verified','shopName':'Store','itemId':'item','originalStatus':'accepted','promotionStatus':'accepted_pending_readback','verification':'matched','targets':[{'row':2,'sku':'SKU-A','originalPrice':100,'salePrice':80}],'before':{'discountId':7,'variants':[{'id':11,'skuId':21,'sku':'SKU-A','originalPrice':90,'salePrice':70}]}}
        payload={'cursor':1,'phase':'complete','done':True,'records':[{'batchId':'b1','row':2,'sku':'SKU-A','originalPrice':100,'salePrice':80,'status':'complete','products':[product]}]}
        with tempfile.TemporaryDirectory() as temp:
            result=self.run_script(payload,temp)
            self.assertEqual(result.returncode,0,result.stderr)
            summary=json.loads((Path(temp)/'work/latest-status.json').read_text(encoding='utf-8'))
            self.assertEqual(summary['verified'],1)
            self.assertEqual(summary['skus'],1)
            self.assertTrue((Path(temp)/'outputs/调价前变种价格备份.csv').is_file())
            with (Path(temp)/'outputs/调价进度.csv').open(encoding='utf-8-sig') as f:
                rows=list(csv.reader(f))
            self.assertEqual(rows[1][1],'SKU-A')
            self.assertNotIn('stock',''.join(p.read_text(encoding='utf-8-sig') for p in (Path(temp)/'outputs').glob('*.csv')).lower())

    def test_inventory_field_is_rejected_before_writing(self):
        payload={'records':[{'batchId':'b1','row':2,'sku':'SKU-A','products':[],'stockData':[1]}]}
        with tempfile.TemporaryDirectory() as temp:
            result=self.run_script(payload,temp)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Inventory field is forbidden',result.stderr)
            self.assertFalse((Path(temp)/'work').exists())
            self.assertFalse((Path(temp)/'outputs').exists())

if __name__=='__main__':unittest.main()
