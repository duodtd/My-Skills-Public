import argparse, json, math
from pathlib import Path
from decimal import Decimal, InvalidOperation
import openpyxl

HEADERS=[('Product ID',),('Cost','成本'),('SKU orders','SKU 订单数'),('Gross revenue','总收入'),('Product ad clicks','点击数')]
COLS=[2,11,12,14,16]

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('root',type=Path); ap.add_argument('work_dir',type=Path)
    ap.add_argument('--stores',nargs='+'); ap.add_argument('--allow-missing',action='store_true')
    args=ap.parse_args(); root=args.root.resolve(strict=True)
    available={p.name:p for p in root.glob('TK-*') if p.is_dir()}
    names=sorted(set(args.stores) if args.stores else available)
    if not names or any(n not in available for n in names): raise ValueError('TK store missing')
    sources=[]; missing=[]
    for name in names:
        for period in ['周','月']:
            p=available[name]/(period+'.xlsx')
            (sources if p.is_file() else missing).append(p)
    if missing and not args.allow_missing: raise ValueError('Missing: '+str(missing))
    if not sources: raise ValueError('No source files')
    dest=args.work_dir.resolve(); dest.mkdir(parents=True,exist_ok=True)
    manifest=[]
    for p in sources:
        wb=openpyxl.load_workbook(p,read_only=True,data_only=False)
        try:
            if wb.sheetnames!=['Data']: raise ValueError(f'{p}: expected only Data sheet')
            ws=wb.active; ws.reset_dimensions(); rows=[]; converted=0
            for n,row in enumerate(ws.iter_rows(),1):
                cells=[row[i] if i<len(row) else None for i in COLS]
                vals=[c.value if c is not None else None for c in cells]
                if n==1:
                    if any(v not in h for v,h in zip(vals,HEADERS)): raise ValueError(f'{p}: headers {vals}')
                else:
                    if vals[0] is not None and not isinstance(vals[0],str): raise ValueError(f'{p}:C{n}: ID is not text')
                    for j,c in enumerate(cells):
                        if c is not None and c.data_type in ('f','e'): raise ValueError(f'{p}:{c.coordinate}: formula/error {c.value!r}')
                        if j==0: continue
                        v=vals[j]
                        if v is None or (isinstance(v,str) and not v.strip()): vals[j]=None; continue
                        try:
                            if isinstance(v,bool): raise ValueError('Boolean')
                            d=Decimal(str(v).strip())
                            if not d.is_finite(): raise ValueError('Non-finite')
                            numeric=int(d) if d==d.to_integral() else float(d)
                            if not math.isfinite(numeric) or (isinstance(numeric,int) and abs(numeric)>2**53-1): raise ValueError('Unsafe precision')
                            if Decimal(str(numeric))!=d: raise ValueError('Precision loss')
                            vals[j]=numeric; converted+=isinstance(v,str)
                        except (InvalidOperation,ValueError,OverflowError) as exc:
                            raise ValueError(f'{p}:{c.coordinate}: invalid metric {v!r}') from exc
                rows.append(vals)
            if not rows: raise ValueError(f'{p}: empty sheet')
            name=f'{p.parent.name}-{p.stem}广告数据源.xlsx'
            data=dest/(name+'.json'); data.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
            manifest.append({'source':str(p),'name':name,'data':str(data),'rows':len(rows)-1,'converted':converted})
        finally: wb.close()
    output=dest/'manifest.json';output.write_text(json.dumps(manifest,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'manifest':str(output),'files':len(manifest),'rows':sum(x['rows'] for x in manifest),'converted':sum(x['converted'] for x in manifest),'missing':list(map(str,missing))},ensure_ascii=False))

if __name__=='__main__': main()
