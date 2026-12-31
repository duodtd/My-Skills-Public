"""Read-only Kdocs inventory and opt-in, missing-only local exports."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

CLOUD = os.environ.get("KDOCS_INVENTORY_PATH", "").strip().strip("/")
ROOT = Path("W:/TH1/000盘货单")
NAME = re.compile(re.escape(os.environ.get("KDOCS_INVENTORY_PREFIX", "")) + r"([0-9]{8}(?:-[A-Z])?)盘货单\.xlsx", re.I)
HEADERS = [
    "公司SKU", "序号", "图片", "产品编号", "SKU", "中英SKU", "总数量", "每箱的规格和数量",
    "SKU包装\n长/cm", "SKU包装\n宽/cm", "SKU包装\n高/cm", "SKU包装\n重/g",
    "定价参考", "参考链接1", "参考链接2", "参考链接3", "购买链接",
]


class StopSync(RuntimeError):
    """Session-wide error, not a reason to issue additional requests."""


def cli(*args):
    p = subprocess.run(["kdocs-cli", *args, "--timeout", "120000"],
                       capture_output=True, encoding="utf-8", errors="replace")
    if p.returncode:
        for code in ("400006", "429001", "429002"):
            if code in p.stderr:
                raise StopSync(f"金山接口 {code}，检查登录状态或额度")
        if re.search("权限|forbidden|403|协作已关闭", p.stderr, re.I):
            raise RuntimeError("金山权限不足，请联系所有者授权")
        raise RuntimeError(f"金山 {args[0]} {args[1]} 请求失败，退出码 {p.returncode}")
    return json.loads(p.stdout)


def pages(action, *args):
    seen = set()
    while True:
        response = cli("drive", action, *args, "--page-size", "500")
        yield from response["items"]
        token = response.get("next_page_token")
        if not token:
            return
        if token in seen:
            raise StopSync("目录分页异常")
        seen.add(token)
        args = (*args[:2], "--page-token", token)


def locate():
    if not CLOUD:
        raise StopSync("请先设置 KDOCS_INVENTORY_PATH")
    matches = [item for item in pages("search-folders", "--keyword", CLOUD.split("/")[-1])
               if item["type"] == "folder" and item.get("path", "").strip("/") == CLOUD]
    if len(matches) != 1:
        raise StopSync(f"需唯一定位 {CLOUD}，实际匹配 {len(matches)} 个目录")
    return matches[0]["id"]


def listing(folder):
    batches, excluded = {}, []
    for f in pages("list-files", "--parent-id", folder):
        name = f["name"]
        m = NAME.fullmatch(name)
        if f["type"] != "file" or not m:
            excluded.append(name)
            continue
        batch = m[1].upper()
        datetime.datetime.strptime(batch[:8], "%Y%m%d")
        if batch in batches:
            raise StopSync("同批次多份盘货单，需先核对 " + batch)
        batches[batch] = f
    return dict(sorted(batches.items())), excluded


def status(root, batch, name):
    d = root / batch
    if d.is_symlink() or getattr(d, "is_junction", lambda: False)():
        return "目录为链接，跳过"
    if not d.exists():
        return "缺目录"
    if not d.is_dir() or d.resolve().parent != root.resolve():
        return "路径冲突"
    if (d / name).is_file():
        return "已有"
    if any("盘货单" in p.name and p.suffix.lower() in {".xlsx", ".xls", ".xlsm", ".et"}
           for p in d.iterdir()):
        return "已有其他盘货单，需核对"
    return "缺文件"


def grid(f, ws, tmp, top, bottom, left, right):
    params = dict(file_id=f["id"], worksheet_id=ws["sheetId"], response_mode="full",
                  range=dict(rowFrom=top, rowTo=bottom, colFrom=left, colTo=right))
    request = tmp / "range.json"
    request.write_text(json.dumps(params), encoding="utf8")
    resp = cli("sheet", "get-range-data", "--file", str(request))
    if resp.get("warnings") or resp.get("result", "ok") != "ok":
        raise ValueError("表格响应不完整")
    return resp["detail"]["rangeData"]


def norm(s):
    return re.sub(r"\s+", "", str(s)).upper()


def read_source(f, tmp):
    info = cli("sheet", "get-sheets-info", "--file-id", f["id"])
    ws, = [x for x in info["detail"]["sheetsInfo"] if x["sheetName"] == "TH"]
    bottom, right = ws["rowTo"], ws["colTo"]
    if bottom > 100000 or right > 512 or ws.get("isEmpty"):
        raise ValueError("TH 使用区域异常，请检查实际表头与数据范围")
    head = grid(f, ws, tmp, 0, 0, 0, right)
    cols = []
    missing = []
    for j, h in enumerate(HEADERS):
        matches = [c["colFrom"] for c in head if norm(c.get("cellText", "")) == norm(h)]
        # Some TH sheets repeat 序号 in a later accounting block.
        if j == 1 and len(matches) > 1 and 1 in matches and cols == [0]:
            matches = [1]
        if not matches and 8 <= j <= 11:
            missing.append(norm(h))
            cols.append(None)
        elif len(matches) == 1:
            cols.append(matches[0])
        else:
            raise ValueError("缺失或重复表头 " + norm(h))
    # Read the entire product number column, including non-contiguous blocks.
    keep = []
    for start in range(2, bottom+1, 1000):
        for c in grid(f, ws, tmp, start, min(start+999, bottom), cols[3], cols[3]):
            if str(c.get("cellText") or "").strip():
                if c["rowFrom"] != c["rowTo"]:
                    raise ValueError("产品编号存在合并行，请核实 SKU 范围")
                keep.append(c["rowFrom"])
    keep = sorted(set(keep))
    if not keep:
        raise ValueError("无产品编号，未生成空表")
    rows = {i: {} for i in keep}
    # Chunk reads over the selected bands and map by source coordinates.
    groups = []
    for i in keep:
        if not groups or i - groups[-1][0] >= 80:
            groups.append([i, i])
        groups[-1][1] = i
    for start, end in groups:
        for c in grid(f, ws, tmp, start, end, 0, max(x for x in cols if x is not None)):
            i, col = c["rowFrom"], c["colFrom"]
            if col not in cols:
                continue
            if i not in rows:
                if c["rowTo"] > i and any(i <= k <= c["rowTo"] for k in keep):
                    raise ValueError("合并区域跨越筛选边界")
                continue
            rows[i][cols.index(col)] = c
    return rows, missing


def image_preflight(files, root, include_dirs):
    """Check every candidate before starting any attachment downloads."""
    ready, pending, errors = {}, [], {}
    for b, f in files.items():
        state = status(root, b, f["name"])
        print(b, state, flush=True)
        if state != "缺文件" and not (include_dirs and state == "缺目录"):
            if state not in ("已有", "缺目录"):
                errors[b] = state
            continue
        try:
            work = Path("work").resolve()
            work.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=work, prefix="image-check-") as tmp:
                source = read_source(f, Path(tmp))
            local, missing = [], []
            for i, row in source[0].items():
                pic = row.get(2, {})
                if pic.get("tag") == "attachment" and pic.get("picData"):
                    continue
                if pic.get("tag") == "local" or (pic.get("isCellPic") and pic.get("sha1")):
                    local.append(i + 1)
                else:
                    missing.append(i + 1)
            if local:
                pending.append((b, f, len(local)))
            if missing:
                errors[b] = "图片缺失或格式异常，TH 行号 " + str(missing)
            if not local and not missing:
                ready[b] = source
        except StopSync:
            raise
        except Exception as exc:
            errors[b] = str(exc)[:200]
    if pending:
        print("请先在金山文档中逐份打开以下盘货单，等商品图加载出来后回复“已打开”，无需编辑或保存。")
        for b, f, count in pending:
            print("待打开", b, f["name"], f.get("link_url") or "", "图片尚未就绪", count)
    for b, error in errors.items():
        print("单独核对", b, error)
    print("图片已就绪", list(ready), "待打开", len(pending), "异常", len(errors), flush=True)
    return ready, pending, errors


def photo(f, cell, path):
    from PIL import Image
    if not cell.get("picData") or cell.get("tag") != "attachment":
        raise ValueError(f"第 {path.stem} 行图片附件无法定位")
    data = cli("drive", "download-attachment", "--file-id", f["id"],
               "--attachment-id", cell["picData"])
    try:
        with urllib.request.urlopen(data["download_url"], timeout=60) as response:
            raw = response.read()
    except Exception as e:
        raise RuntimeError("金山图片下载失败 " + type(e).__name__) from None
    if data.get("size") and len(raw) != int(data["size"]):
        raise ValueError("图片大小校验失败")
    path.write_bytes(raw)
    with Image.open(path) as im:
        if im.format not in ("PNG", "JPEG"):
            raise ValueError("需核实图片格式 " + str(im.format))
        scale = min(74 / im.width, 74 / im.height)
        result = dict(file=path.as_posix(), type=im.format.lower(),
                      width=max(1, round(im.width*scale)), height=max(1, round(im.height*scale)))
        im.verify()
    return result

def prepare(batch, f, tmp, source=None):
    rows, missing = source if source is not None else read_source(f, tmp)
    matrix = [HEADERS, [None]*4 + ["这列不要动"] + [None]*12]
    styles = [[1,4,9,4,4,10,11,6,12,12,12,12,"price",4,4,4,13],
              [10,4,14,10,15,16,10,17,4,4,4,18,4,4,4,4,4]]
    merges, pics = ["E2:F2"], []
    nformula = blank = 0
    for k, (i, row) in enumerate(rows.items(), 3):
        line = []
        style = [19,20,27,19,19,23,24,6,7,7,7,7,"price",25,25,25,4]
        for j in range(len(HEADERS)):
            c = row.get(j, {})
            v = (c.get("understandableType") or {}).get("value", c.get("cellText"))
            if j == 2:
                v = None
            elif c.get("fmlaText"):
                nformula += 1
                if "cellText" not in c and v is None:
                    raise ValueError(f"第 {i+1} 行公式结果缺失")
                blank += v in (None, "")
            if isinstance(v, str) and v.startswith(("=", "#REF!", "#N/A", "#VALUE!", "#DIV/0!",
                                                    "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!")):
                raise ValueError(f"第 {i+1} 行 {HEADERS[j]} 公式未得到有效结果")
            if j in (3, 4, 5) and not str(v or "").strip():
                raise ValueError(f"第 {i+1} 行 {HEADERS[j]} 缺失")
            if j == 12:
                style[j] = "price"
            elif c.get("cell_background_color") == "#FFFFC000":
                style[j] = 32 if j == 5 else 31
            elif c.get("cell_background_color") == "#FFFCE4D3":
                style[j] = "peach"
            if c and c["rowTo"] > i:
                if j not in (1, 7) or not all(n in rows for n in range(i, c["rowTo"]+1)):
                    raise ValueError(f"第 {i+1} 行合并区域需复核")
                letter = chr(65 + j)
                merges.append(f"{letter}{k}:{letter}{k+c['rowTo']-i}")
            line.append(None if v == "" else v)
        assert len(line) == len(style) == len(HEADERS)
        matrix.append(line)
        styles.append(style)
    for i, row in rows.items():
        pics.append(photo(f, row.get(2, {}), tmp / f"{i+1}.pic"))
    return dict(b=batch, name=f["name"], values=matrix, styles=styles, merges=merges,
                pics=pics, missing=missing, formulas=nformula, blank=blank)


def export(folder, root, batch, f, source):
    import workbook
    work = Path("work").resolve()
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, prefix="panhuodan-") as t:
        tmp = Path(t)
        book = prepare(batch, f, tmp, source)
        out = workbook.build(book, tmp)
        workbook.verify(out, book)
        current = listing(folder)[0].get(batch)
        if not current or any(current[key] != f[key] for key in ("id", "name", "version", "size", "mtime")):
            raise RuntimeError("云端版本发生变化，未写入")
        if status(root, batch, f["name"]) != "缺文件":
            raise RuntimeError("本地状态已变化，未写入")
        target = root / batch / f["name"]
        # Stage in the same folder and publish without replacing another writer's file.
        data = out.read_bytes()
        stage = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as stream:
                stage = Path(stream.name)
                stream.write(data)
            if stage.read_bytes() != data:
                raise OSError("写入临时文件后回读不一致")
            if os.name == "nt":
                stage.rename(target)  # Windows rename fails if destination exists.
            else:
                os.link(stage, target)
        finally:
            if stage is not None:
                stage.unlink(missing_ok=True)
        workbook.verify(target, book)
        print(batch, "已补齐", "产品", len({r[3] for r in book["values"][2:]}),
              "SKU及图片", len(book["pics"]), "已转值", book["formulas"],
              "定价参考空白", sum(row[12] is None for row in book["values"][2:]),
              "公式结果空白", book["blank"], "剩余公式 0", "缺列留空", book["missing"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", nargs="?", default="list", choices=["list", "check", "mkdir", "preflight", "sync"])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--batch", action="append", help="可重复指定批次")
    parser.add_argument("--create-dirs", action="store_true")
    a = parser.parse_args()
    if a.create_dirs and a.mode != "sync":
        parser.error("--create-dirs 仅用于 sync")
    folder = locate()
    files, excluded = listing(folder)
    print(CLOUD, "匹配", len(files), "跳过", excluded)
    if a.batch:
        requested = {x.upper() for x in a.batch}
        if requested - files.keys():
            raise StopSync("未找到指定批次 " + str(requested - files.keys()))
        files = {b: f for b, f in files.items() if b in requested}
    if a.mode == "list":
        for b, f in files.items():
            print(b, f["name"])
        return 0
    if not a.root.is_dir():
        raise StopSync("请先检查本地根目录或网络盘连接")
    failed = 0
    if a.mode in ("sync", "preflight"):
        ready, pending, errors = image_preflight(files, a.root, a.create_dirs or a.mode == "preflight")
        if pending:
            return 3  # Return the complete reminder before creating any folders or downloading.
        if a.mode == "preflight":
            return int(bool(errors))
    for b, f in files.items():
        if a.mode == "sync" and b in errors:
            failed += 1
            continue
        try:
            state = status(a.root, b, f["name"])
            print(b, state, flush=True)
            if a.mode == "sync" and state in ("缺文件", "缺目录") and b not in ready:
                if state == "缺目录" and not a.create_dirs:
                    print(b, "仅同步已有目录，跳过")
                else:
                    print(b, "状态已变化，请重新检查图片")
                failed += 1
                continue
            if state == "缺目录" and (a.mode == "mkdir" or a.create_dirs):
                (a.root / b).mkdir()
                state = status(a.root, b, f["name"])
                if state != "缺文件":
                    raise RuntimeError("目录创建后状态异常")
                print(b, "已建目录")
            if a.mode == "sync" and state == "缺文件":
                export(folder, a.root, b, f, ready[b])
            elif state not in ("已有", "缺文件", "缺目录") or (a.mode == "sync" and state == "缺目录"):
                failed += 1
        except StopSync:
            raise
        except Exception as exc:
            print(b, "未通过", type(exc).__name__, str(exc)[:200])
            failed += 1
    print("核对批次", len(files), "异常或待处理", failed)
    return int(bool(failed))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except StopSync as exc:
        raise SystemExit(str(exc))


