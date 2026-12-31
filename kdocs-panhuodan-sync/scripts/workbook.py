from lxml import etree as E
from pathlib import Path
import zipfile,json,copy,string,subprocess,sys
import openpyxl
assets=Path(__file__).resolve().parents[1]/'assets'
if not __debug__:
    raise RuntimeError("必须启用工作簿校验，请勿使用 python -O")
X='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
P='{http://schemas.openxmlformats.org/package/2006/relationships}'
sheet='xl/worksheets/sheet1.xml'
rel='xl/worksheets/_rels/sheet1.xml.rels'
sample=E.parse(str(assets/'layout.xml')).getroot()
def dump(x):return E.tostring(x,encoding='UTF-8',xml_declaration=True,standalone=True)
sty=E.fromstring((assets/'styles.xml').read_bytes())
fills=sty.find(X+'fills')
fill=E.SubElement(fills,X+'fill')
E.SubElement(E.SubElement(fill,X+'patternFill',patternType='solid'),X+'fgColor',rgb='FFFCE4D3')
fills.set('count',str(len(fills)))
xfs=sty.find(X+'cellXfs')
xf=copy.deepcopy(xfs[19]);xf.set('fillId',str(len(fills)-1));xf.set('applyFill','1');xfs.append(xf)
price_style = len(xfs)
price_xf = copy.deepcopy(xfs[7])
price_xf.set('fillId',str(len(fills)-1))
price_xf.set('applyFill','1')
xfs.append(price_xf)
xfs.set('count',str(len(xfs)))
def build(o, tmp):
    runtime=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node'
    (tmp/'books.json').write_text(json.dumps([o],ensure_ascii=False),encoding='utf8')
    command=[runtime/'bin/node.exe',Path(__file__).with_name('build.mjs'),runtime/'package.json']
    p=subprocess.run(command,cwd=tmp,capture_output=True,encoding='utf8',errors='replace')
    if p.returncode:
        raise RuntimeError('表格导出失败 '+p.stderr[-400:])

    b=o['b']
    z=zipfile.ZipFile(tmp/(b+'.draft.xlsx'))
    root=E.fromstring(z.read(sheet));rels=E.fromstring(z.read(rel))
    sd=root.find(X+'sheetData')
    for node in list(root)[:root.index(sd)]:root.remove(node)
    for i,part in enumerate(list(sample)):
        cp=copy.deepcopy(part)
        if cp.tag==X+'dimension':cp.set('ref','A1:Q'+str(len(o['values'])))
        root.insert(i,cp)
    links=E.Element(X+'hyperlinks')
    for i,row in enumerate(sd,1):
        assert int(row.get('r'))==i
        if i>2:
            import math,unicodedata
            def lines(v,w):
                return sum(max(1,math.ceil(sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in line)/w)) for line in str(v or '').split('\n'))
            ht=max(60, max(lines(o['values'][i-1][col],width) for col,width in [(0,12),(4,16),(5,30)])*25)
            row.set('ht',str(ht))
        cells={c.get('r'):c for c in row}
        for c in list(row):row.remove(c)
        for j,style in enumerate(o['styles'][i-1]):
            addr=string.ascii_uppercase[j]+str(i)
            c=cells.get(addr)
            if c is None:c=E.Element(X+'c',r=addr)
            c.set('s',str({'peach':price_style-1,'price':price_style}.get(style,style)))
            row.append(c)
            val=o['values'][i-1][j]
            if i>2 and j>=13 and isinstance(val,str) and val.startswith(('https://','http://')):
                rid='link'+addr
                E.SubElement(links,X+'hyperlink',ref=addr,attrib={'{'+R+'}id':rid})
                E.SubElement(rels,P+'Relationship',Id=rid,Target=val,TargetMode='External',Type=R+'/hyperlink')
    if len(links):root.insert(root.index(root.find(X+'pageMargins')),links)
    mods={sheet:dump(root),rel:dump(rels),'xl/styles.xml':dump(sty),'xl/theme/theme1.xml':(assets/'theme1.xml').read_bytes()}
    drawing='xl/drawings/drawing1.xml'
    dr=E.fromstring(z.read(drawing))
    for anchor in dr:
        origin=anchor.find('{*}from')
        k=int(origin.find('{*}row').text)
        ht=float(sd[k].get('ht'))
        offset=origin.find('{*}rowOff')
        offset.text=str(int(offset.text)+round((ht-60)*6350))
    mods[drawing]=dump(dr)
    wb=E.fromstring(z.read('xl/workbook.xml'))
    E.SubElement(wb,X+'calcPr',calcMode='autoNoTable',iterate='1',iterateCount='100',iterateDelta='0.001')
    mods['xl/workbook.xml']=dump(wb)
    out=tmp/o['name']
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as dest:
        for name in z.namelist():dest.writestr(name,mods.get(name,z.read(name)))
        assert 'xl/theme/theme1.xml' in z.namelist()
    z.close()
    return out

def verify(path,o):
    with zipfile.ZipFile(path) as z:
        assert not z.testzip()
        assert not E.fromstring(z.read('xl/worksheets/sheet1.xml')).findall('.//{*}f')
    wb=openpyxl.load_workbook(path)
    assert wb.sheetnames==['TH']
    ws=wb['TH']
    assert ws.max_row==len(o['values']) and ws.max_column==17
    assert ws.freeze_panes=='A3'
    assert {str(m) for m in ws.merged_cells.ranges}==set(o['merges']),str(ws.merged_cells)
    assert len(ws._images)==len(o['pics'])
    for k,pic in enumerate(ws._images):
        assert pic.anchor._from.row==k+2 and pic.anchor._from.col==2
        assert pic._data()==Path(o['pics'][k]['file']).read_bytes()
    for i,vals in enumerate(o['values'],1):
        for j,val in enumerate(vals,1):
            c=ws.cell(i,j)
            assert c.data_type not in ('e','f')
            assert c.value==val,(o['b'],c.coordinate,str(c.value)[:80],str(val)[:80])
            if i>2 and j>=14 and isinstance(val,str) and val.startswith(('https://','http://')):assert c.hyperlink.target==val
    wb.close()


