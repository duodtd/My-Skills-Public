"""Extract SKU and promotional targets without modifying the source workbook."""
import argparse, hashlib, json, math
from pathlib import Path
import openpyxl

def extract(path, sheet=None):
    wb=openpyxl.load_workbook(path,read_only=True,data_only=True)
    selected=[]
    for ws in ([wb[sheet]] if sheet else wb.worksheets):
        rows=list(ws.iter_rows(values_only=True))
        if not rows:continue
        names={str(v).strip():i for i,v in enumerate(rows[0]) if v is not None}
        if all(k in names for k in ('SKU','调价')):selected.append((ws.title,names,rows))
    if len(selected)!=1:raise ValueError('Specify the one sheet containing SKU and 调价')
    title,names,rows=selected[0];targets={};errors=[]
    for rownum,row in enumerate(rows[1:],2):
        if not any(v is not None for v in row):continue
        sku=row[names['SKU']];price=row[names['调价']]
        if not isinstance(sku,str) or not sku.strip() or sku!=sku.strip():errors.append({'row':rownum,'reason':'SKU must be exact nonblank text, without outer spaces'});continue
        if not isinstance(price,(int,float)) or isinstance(price,bool) or not math.isfinite(price) or price<=0:errors.append({'row':rownum,'sku':sku,'reason':'调价 must have a positive finite numeric value'});continue
        shop=row[names['店铺']] if '店铺' in names else None
        if '店铺' in names and (not isinstance(shop,str) or not shop.strip()):errors.append({'row':rownum,'sku':sku,'reason':'Missing shop'});continue
        key=(shop,sku)
        if key in targets:
            if targets[key]['salePrice']!=price:errors.append({'row':rownum,'sku':sku,'reason':'Conflicting duplicate target'})
            else:targets[key].setdefault('duplicateRows',[]).append(rownum)
            continue
        targets[key]={'row':rownum,'sku':sku,'salePrice':price,**({'shopName':shop} if shop else {})}
    wb.close()
    if errors:raise ValueError(json.dumps(errors,ensure_ascii=False))
    if not targets:raise ValueError('No targets')
    return {'source':str(path.resolve()),'sheet':title,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'targets':list(targets.values())}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('input',type=Path);parser.add_argument('--sheet');parser.add_argument('--output',required=True,type=Path);args=parser.parse_args()
    if args.input.resolve()==args.output.resolve():parser.error('Output must not overwrite source')
    result=extract(args.input,args.sheet);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'targets':len(result['targets']),'sheet':result['sheet'],'sha256':result['sha256']}))
