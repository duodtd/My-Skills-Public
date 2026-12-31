"""金山在线盘货单 -> 新品导入信息表。仅显式 --apply 追加。"""
import argparse
import collections
from decimal import Decimal, InvalidOperation
import json
import os
import re
import subprocess
import sys
import tempfile
import time

FOLDER = os.environ.get("KDOCS_INVENTORY_FOLDER_ID", "").strip()
TARGET = os.environ.get("KDOCS_PRODUCT_FILE_ID", "").strip()
LINK = os.environ.get("KDOCS_PRODUCT_URL", "").strip()
GREEN, ORANGE, WHITE = "#FF70AD47", "#FFFFC000", "#FFFFFFFF"
HEAD = ["SKU", "中英SKU", "盘货单", "长（cm）", "宽（cm）", "高（cm）", "重量（g）*", "定价"]
PACK = ["SKU包装长/cm", "SKU包装宽/cm", "SKU包装高/cm", "SKU包装重/g", "定价参考"]
FIELDS = ["长", "宽", "高", "重量", "定价"]
NAME = re.compile(r"[^0-9/\\]*?(\d{8}(?:-[A-Za-z])?)盘货单\.xlsx", re.I)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def api(service, action, **args):
    # CLI JSON transport only. Never download, export or cache a workbook.
    f = tempfile.NamedTemporaryFile("w", encoding="utf8", delete=False, suffix=".json")
    path = f.name
    try:
        with f:
            json.dump(args, f, ensure_ascii=False)
        p = subprocess.run(["kdocs-cli", service, action, "--file", path, "--timeout", "90000"],
                           capture_output=True, encoding="utf8", timeout=110)
        if p.returncode:
            raise RuntimeError(action + " 失败 " + p.stderr[:350])
        r = json.loads(p.stdout)
        check(not r.get("code") and r.get("result", "ok") == "ok", action + " 失败 " + str(r.get("msg", "")))
        return r.get("data", r).get("detail", r.get("data", r))
    finally:
        os.unlink(path)


def catalog():
    result = collections.defaultdict(list)
    args = dict(parent_id=FOLDER, page_size=500, filter_type="file")
    while True:
        page = api("drive", "list-files", **args)
        for item in page["items"]:
            m = NAME.fullmatch(item["name"].strip())
            if (item.get("type") == "file" and m and "已到货" not in item["name"]
                    and not item["name"].startswith("~$") and item.get("parent_id", FOLDER) == FOLDER):
                result[m[1].upper()].append(item)
        token = page.get("next_page_token")
        if not token:
            return result
        check(token != args.get("page_token"), "目录分页异常")
        args["page_token"] = token


def locate(fid, name):
    sheets = api("sheet", "get-sheets-info", file_id=fid)["sheetsInfo"]
    matches = [s for s in sheets if s["sheetName"] == name]
    check(len(matches) == 1, "找不到唯一的工作表 " + name)
    s = matches[0]
    return (fid, s["sheetId"]), s["rowTo"]


def grid(sheet, start, end, left, right, mode="full"):
    data = {}
    for a in range(start, end+1, 500):
        b = min(end, a+499)
        res = api("sheet", "get-range-data", file_id=sheet[0], worksheet_id=sheet[1],
                  response_mode=mode, range=dict(rowFrom=a, rowTo=b, colFrom=left, colTo=right))
        for c in res["rangeData"] or []:
            data[c["rowFrom"], c["colFrom"]] = c
    return data


def text(data, i, j):
    return str(data.get((i, j), {}).get("cellText") or "").strip()


def number(value):
    try:
        d = Decimal(str(value).replace(",", ""))
        if d.is_finite():
            return format(d, "f") if d != 0 else "0"
    except InvalidOperation:
        pass
    return None


def value(cell):
    kind = cell.get("understandableType") or {}
    raw = kind.get("value") if kind.get("type") in ("double", "number", "integer") else None
    display = str(cell.get("cellText") or "").strip()
    if raw is not None:
        return number(raw) or ""
    return number(display) or display


def parse_source(ef, pack, end, batch):
    check([text(ef, 0, j) for j in (4, 5)] == HEAD[:2], batch + " E/F 表头变化")
    check(["".join(text(pack, 0, j).split()) for j in range(25, 30)] == PACK, batch+" Z–AD 表头变化")
    rows, other = [], collections.Counter()
    for i in range(1, end+1):
        name = text(ef, i, 5)
        color = (ef.get((i,5), {}).get("cell_background_color") or "").upper()
        if not name:
            check(not (color in (GREEN, ORANGE) and text(ef,i,4)), f"{batch} 第{i+1}行中英SKU为空")
            continue
        if color not in (GREEN, ORANGE):
            if color and color not in (WHITE, "#00000000"):
                other[color] += 1
            continue
        sku = text(ef, i, 4)
        check(sku and not sku.startswith(("#", "=")) and not name.startswith(("#", "=")),
              f"{batch} 第{i+1}行 SKU 或中英SKU异常")
        vals = [value(pack.get((i, j), {})) for j in range(25, 30)]
        for j in range(5):
            if vals[j] and number(vals[j]) is None and not (j == 4 and "不卖" in vals[j] and not vals[j].startswith(("=","#"))):
                print(f"{batch} 第{i+1}行 {sku} {FIELDS[j]} 非数值，留空并待核对")
                vals[j] = ""
        rows.append((i+1, [sku, name, batch, *vals], color))
    if other:
        print(batch, "未选其他底色", dict(other))
    return rows


def load_source(item, batch):
    sheet, end = locate(item["id"], "TH")
    ef = grid(sheet, 0, end, 4, 5)
    pack = grid(sheet, 0, end, 25, 29, "structured")
    return parse_source(ef, pack, end, batch)


def target():
    sheet, end = locate(TARGET, "价格表")
    data = grid(sheet, 0, end, 0, 7)
    check([text(data, 0, j) for j in range(8)] == HEAD, "价格表 A–H 表头不符")
    return sheet, end, data


def readrow(data, i):
    return [text(data, i, j) for j in range(3)] + [value(data.get((i, j), {})) for j in range(3, 8)]


def key(row):
    return row[0].strip().casefold()


def missing(row):
    return [field for field, val in zip(FIELDS, row[3:]) if not val or
            (number(val) is not None and Decimal(number(val)) <= 0) or
            (number(val) is None and not (field == "定价" and "不卖" in val))]


def changed(a, b):
    return [j for j,(x,y) in enumerate(zip(a,b)) if x != y and not
            (j >= 3 and number(x) is not None and number(y) is not None
             and Decimal(number(x)) == Decimal(number(y)))]


def same(a, b):
    return not changed(a, b)


def plan(data, end, incoming):
    old = {}
    for i in range(1, end+1):
        row = readrow(data, i)
        if not any(row):
            continue
        check(row[0] and key(row) not in old, f"价格表第{i+1}行主键为空或重复 {row[0]}")
        old[key(row)] = (i, row, data.get((i, 1), {}).get("cell_background_color"))
    groups = collections.defaultdict(list)
    for record in incoming:
        groups[key(record[1])].append(record)
    new, existing, conflicts = [], [], []
    for k, records in groups.items():
        source_line, row, color = records[0]
        if any(not same(r, row) or c != color for _, r, c in records[1:]):
            conflicts.append((row[0], "来源不一致", [(r[2], n) for n,r,_ in records]))
        elif k in old:
            i, saved, fill = old[k]
            dif = [HEAD[j] for j in changed(row, saved) if j < 3 or row[j]]
            if not dif and fill == color:
                existing.append((i, saved, color))
                supplied = [f for f in missing(row) if f not in missing(saved)]
                if supplied:
                    print("来源缺失、在线已补齐，保留",row[2],i+1,row[0],row[1],supplied)
            else:
                conflicts.append((row[0], f"源 {row[2]} 第{source_line}行，价格表第{i+1}行", dif + (["底色"] if color != fill else [])))
        else:
            new.append((end+1+len(new), row, color))
        if len(records)>1:
            print(row[0], "重复来源", [(r[2], n) for n,r,_ in records])
    return new, existing, conflicts


def operations(records):
    out = []
    for i, row, fill in records:
        for j, val in enumerate(row):
            literal = "'" + val if val.startswith(("=", "+", "-", "@", "'")) else val
            out.append(dict(row_from=i,row_to=i,col_from=j,col_to=j,
                            op_type="cell_operation_type_formula",formula=literal))
        for a,b,align in [(0,0,1),(1,1,1),(2,2,2),(3,6,3),(7,7,3)]:
            color = fill if a == 1 else WHITE
            font = dict(name="Microsoft YaHei", dy_height=200, bls=a==7,
                        color=dict(type=2,value=0xff235875 if a==7 else 0xff203649,tint=0))
            xf = dict(alc_h=align, alc_v=1, font=font,
                      fill=dict(type=1,back=dict(type=2,value=int(color[1:],16),tint=0),
                                fore=dict(type=255,value=0,tint=0)))
            out.append(dict(row_from=i,row_to=i,col_from=a,col_to=b,
                            op_type="cell_operation_type_format",xf=xf))
    return out

def differences(data, records):
    errors = []
    for i, row, color in records:
        if not same(readrow(data, i), row):
            errors.append((i+1, "值"))
        for j, val in enumerate(row):
            cell = data.get((i,j), {})
            if cell.get("fmlaText") or cell.get("cellValueType") == "formula":
                errors.append((i+1,j+1,"公式"))
            if val and j>=3 and number(val) is not None and (cell.get("understandableType") or {}).get("type") not in ("double","integer","number"):
                errors.append((i+1,j+1,"非数值"))
            if val and cell.get("cell_background_color") != (color if j == 1 else WHITE):
                errors.append((i+1,j+1,"底色"))
    return errors


def append(sheet, original_end, original, records):
    saved = 0
    for offset in range(0,len(records),30):
        block = records[offset:offset+30]
        first,last = block[0][0],block[-1][0]
        current, end, before = target()
        check(current==sheet and end==first-1, "价格表范围变化，请重新预览")
        check(all(readrow(original,i)==readrow(before,i) for i in range(original_end+1)),
              "价格表已有数据发生变化，请重新预览")
        check(not differences(before,records[:offset]), "前一组数据发生变化")
        check(not any(c.get("cellText") or c.get("fmlaText") for c in grid(sheet,first,last,0,7).values()),
              "追加区非空，停止写入")
        print("本组价格表行号", first+1, last+1,flush=True)
        api("sheet","range-data-batch-update",file_id=sheet[0],worksheet_id=sheet[1],
            range_data=operations(block))
        errors = differences(grid(sheet,first,last,0,7),block)
        if errors:
            time.sleep(2)
            errors = differences(grid(sheet,first,last,0,7),block)
        check(not errors, f"写后核对异常 {errors[:12]}，请只读复查")
        saved += len(block)
        print("已回读验证",saved,flush=True)
    final, end, data = target()
    check(final==sheet and end==original_end+len(records), "最终范围变化，请核对")
    check(not differences(data,records), "最终回读与新增记录不符")
    check(all(readrow(original,i)==readrow(data,i) for i in range(original_end+1)), "历史行发生变化")
    print("全表校验完成，共",end,"条")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batches",nargs="*")
    ap.add_argument("--list",action="store_true")
    ap.add_argument("--all",action="store_true")
    ap.add_argument("--apply",action="store_true")
    ap.add_argument("--audit",action="store_true",help="只查在线价格表缺失项")
    args=ap.parse_args()
    if not args.audit and not FOLDER:
        ap.error("请先设置 KDOCS_INVENTORY_FOLDER_ID")
    if (args.audit or args.all or args.batches) and not TARGET:
        ap.error("请先设置 KDOCS_PRODUCT_FILE_ID")
    check(sum(map(bool,[args.batches,args.list,args.all,args.audit]))<=1,"请选择一种批次范围")
    check(not args.apply or args.all or args.batches,"写入需指定批次或 --all")
    if args.audit:
        _, end, data=target()
        count=0
        for i in range(1,end+1):
            row=readrow(data,i)
            if row[0] and missing(row):
                count+=1
                print(i+1,row[2],row[0],row[1],missing(row),row[7])
        print("缺失行数",count)
        return
    files=catalog()
    if args.list or not (args.batches or args.all):
        for batch,items in sorted(files.items()):
            print(batch,[f["name"] for f in items])
        print("可见批次数",len(files))
        return
    batches=sorted(files) if args.all else list(dict.fromkeys(b.upper() for b in args.batches))
    check(batches, "没有符合条件的盘货单")
    incoming=[]
    for batch in batches:
        check(len(files.get(batch,[]))==1, batch+" 没有唯一合格文件")
        item=files[batch][0]
        rows=load_source(item,batch)
        green=sum(c==GREEN for _,_,c in rows)
        print(batch,"绿色",green,"橙色",len(rows)-green,flush=True)
        incoming.extend(rows)
    sheet,end,data=target()
    new,existing,conflicts=plan(data,end,incoming)
    print("计划新增",len(new),"已存在保留",len(existing),"冲突跳过",len(conflicts))
    for batch in batches:
        pending = [i+1 for i,r,_ in new if r[2]==batch]
        kept = sum(r[2]==batch for _,r,_ in existing)
        rejected = {key(r) for _,r,_ in incoming if r[2]==batch and key(r) in {x[0].casefold() for x in conflicts}}
        print(batch,"拟追加",len(pending),"预计行号", (pending[0],pending[-1]) if pending else "无",
              "保留",kept,"冲突SKU",len(rejected))
    for entry in conflicts:
        print("冲突",*entry)
    for group,label in [(existing,"已有行"),(new,"预计行")]:
        for i,row,_ in group:
            if missing(row):
                print("缺失",row[2],label,i+1,row[0],row[1],missing(row))
    conflict_keys={item[0].casefold() for item in conflicts}
    for line,row,_ in incoming:
        if key(row) in conflict_keys and missing(row):
            print("冲突源行缺失",row[2],line,row[0],row[1],missing(row))
    issues=differences(data,existing)
    if issues:
        print("已有记录需核对，未修改",issues)
    if not args.apply:
        print("只读预览，未写入")
    elif new:
        latest=catalog()
        for batch in batches:
            check(len(latest.get(batch,[]))==1 and
                  all(latest[batch][0].get(k)==files[batch][0].get(k) for k in ("id","mtime","version")),
                  batch+" 来源发生变化，停止执行")
        append(sheet,end,data,new)
        print("分批新增已验证",dict(collections.Counter(r[2] for _,r,_ in new)))
        print("新增已核对",len(new),"价格表行号",end+2,end+len(new)+1)
    else:
        print("无新增，未写入")
    print(LINK)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("停止",exc,file=sys.stderr)
        if "--apply" in sys.argv:
            print("如已开始提交，先只读核对已完成的行，勿直接重试。",file=sys.stderr)
        sys.exit(1)

