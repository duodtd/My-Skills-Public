import argparse,json
from pathlib import Path
import openpyxl

def main():
    ap=argparse.ArgumentParser();ap.add_argument('manifest',type=Path);ap.add_argument('output_dir',type=Path);args=ap.parse_args()
    manifest=json.loads(args.manifest.read_text(encoding='utf-8')); total=0
    for item in manifest:
        file=args.output_dir/item['name']; expected=json.loads(Path(item['data']).read_text(encoding='utf-8'))
        wb=openpyxl.load_workbook(file,read_only=True,data_only=False)
        try:
            if wb.sheetnames!=['Data']: raise ValueError(f'{file}: sheet mismatch')
            ws=wb.active;ws.reset_dimensions();count=0
            for n,row in enumerate(ws.iter_rows()):
                count+=1
                if n>=len(expected) or len(row)!=5: raise ValueError(f'{file}: dimensions at row {n+1}')
                for j,(cell,value) in enumerate(zip(row,expected[n])):
                    same=cell.value==value or (value=='' and cell.value is None)
                    wanted='s' if j==0 or n==0 else 'n'
                    if not same or (value not in (None,'') and cell.data_type!=wanted): raise ValueError(f'{file}:{cell.coordinate}: value/type mismatch')
            if count!=len(expected): raise ValueError(f'{file}: row mismatch')
            total+=count-1
        finally: wb.close()
    print(json.dumps({'files':len(manifest),'rows':total,'columns':5,'status':'all passed'},ensure_ascii=False))

if __name__=='__main__': main()
