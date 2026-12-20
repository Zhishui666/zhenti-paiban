import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import fitz
import numpy as np
from inkcheck import event_check


def norm(s):
    return re.sub(r"[\s_]+", "", s).replace("・", "")


def clean(s):
    return norm(re.sub(r"⟦\w+\|([^⟧]*)⟧", r"\1", s))


def audit(f, file=None, quiet=False, extended=False):
    f = Path(f)
    idx = f.stem
    file = Path(file)
    doc = json.loads(file.read_text(encoding="utf8"))
    data = json.loads(f.with_suffix(".layout.json").read_text(encoding="utf8"))
    lines = data["lines"]
    raw = doc
    if data["repair"] != doc["edits"]:
        raise ValueError("结构校订记录有变更")
    b = doc["blocks"]
    p = fitz.open(f)
    c = data["profile"]
    mode = data["mode"]
    src = "".join(clean(k["text"]) for k in b)
    stream = norm("".join(z["text"] for z in lines))
    if data.get("pdf_sha256") != hashlib.sha256(f.read_bytes()).hexdigest():
        raise ValueError("PDF 与排版记录不匹配，不能按此记录验收")
    if (
        data.get("source_sha256")
        != hashlib.sha256(
            json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    ):
        raise ValueError("结构稿已经变更，请重新排版")
    for item, sha in data.get("assets", {}).items():
        if (
            Path(item).name != item
            or not (file.parent / item).is_file()
            or hashlib.sha256((file.parent / item).read_bytes()).hexdigest() != sha
        ):
            raise ValueError("插图文件已变动")
    if src != stream:
        raise ValueError("结构稿与排版文字不一致")
    centers = []
    imgct = 0
    othergap = []
    fspace = []
    tablecells = 0
    dec = Counter()
    chcounts = Counter()
    minpt = 1000
    if len(p) != data["pages"]:
        raise ValueError("PDF 页数与排版记录不一致")

    grp = defaultdict(set)
    errors = []
    margins = []
    gaps = []
    char = []
    footer = []
    blank = []
    orphans = 0
    for i, page in enumerate(p, 1):
        items = [x for x in lines if x["page"] == i]
        actual = norm(page.get_text())
        if not items:
            raise ValueError("PDF 出现未登记页")
        expected_text = norm(
            "".join(l["text"] for l in items)
            + (data["badge"] if i == 1 or doc["mode"] != "student" else "")
            + doc["subject"]
            + f"试题第{i}页（共{len(p)}页）"
        )
        if actual != expected_text:
            errors.append(("整页回读次序或内容不一致", i))

        if abs(page.rect.width - 595.276) > 0.1 or abs(page.rect.height - 841.89) > 0.1:
            errors.append(("纸张", i))
        imgct += len(page.get_image_info())
        dec.update(
            event_check(
                page,
                [e for e in data.get("events", []) if e["page"] == i],
                page.get_drawings(),
                errors,
                centers,
            )
        )
        for block in page.get_text("dict", flags=0)["blocks"]:
            for row in block.get("lines", []):
                for span in row["spans"]:
                    if not span["text"].strip():
                        continue
                    minpt = min(minpt, span["size"])
                    chcounts[span["font"]] += len(re.findall("[一-鿿]", span["text"]))
        for l in items:
            text = l["text"]
            if l["group"]:
                grp[l["group"]].add(i)
            if text and (
                text[0] in "、，。；：！？】《》）”’〕".replace("《", "")
                or text[-1] in "「『“‘（《【〔"
            ):
                errors.append(("punct", i, text[:8], text[-6:]))
            if not text:
                continue
            if (
                l["index"]
                and l["index"] + 1 == l["total"]
                and len(re.sub("[^一-鿿a-zA-Z0-9_]", "", text)) < 2
            ):
                orphans += 1
            if l["kind"] == "table":
                tablecells += len(l["pieces"])
                if norm("".join(l["pieces"])) != norm(text):
                    errors.append(("表格内容不一致", i))
                for piece in l["pieces"]:
                    if norm(piece) not in actual:
                        char.append((i, piece[:12]))
            elif norm(text) not in actual:
                char.append((i, text[:12]))
        if items[0]["kind"] in ("opt", "credit", "note", "fig", "breaks") or items[-1][
            "kind"
        ] in ("sub", "major", "label", "guide", "title", "author"):
            errors.append(("orphan", i))
        if items[0]["index"] > 0 and items[0]["total"] - items[0]["index"] == 1:
            errors.append(("single at head", i))
        if items[-1]["total"] > 1 and not items[-1]["index"]:
            errors.append(("single at tail", i))
        if doc["subject"] + "试题第%d页（共%d页）" % (i, len(p)) not in actual:
            footer.append(i)
        if doc["mode"] == "student" and (
            "【答案】" in actual or "【考查目标】" in actual
        ):
            errors.append(("answer", i))
        scale = 300 / 72
        im = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
        a = np.frombuffer(im.samples, dtype=np.uint8).reshape(im.height, im.width) < 143
        xs = np.where(a.sum(0) > 2)[0]
        margins.append((min(xs), im.width - max(xs) - 1))
        for l, r in zip(items, items[1:]):
            if set([l["kind"], r["kind"]]) & {"fig", "table"}:
                continue
            special = bool(
                set([l["kind"], r["kind"]]) & {"subject", "source", "detail"}
            )
            h = int(l["y"] * scale)
            h2 = int(r["y"] * scale)
            aside = [q for q in items if q.get("aside") and q["b"] in (l["b"], r["b"])]
            xx = (
                round(
                    (595.276 - c["width_mm"] * 72 / 25.4) * scale / 2
                    + (max(q["aside"][1] for q in aside) + 3) * scale
                )
                if aside
                else 0
            )
            mid = (h + h2) // 2
            low = np.where(a[h - 18 : mid, xx:].sum(1) > 0)[0]
            high = np.where(a[mid : h2 + 20, xx:].sum(1) > 0)[0]
            if len(low) and len(high):
                gap = float(mid + high[0] - (h - 18 + low[-1]) - 1) * 25.4 / 300
                if special:
                    othergap.append(gap)
                else:
                    gaps.append(gap)
                if gap < 3 and mode == "class":
                    errors.append(("净空不足", i, l["b"], r["b"], round(gap, 2)))
        fp = c["footer_mm"] * 72 / 25.4
        ht = items[-1]["y"] + max(
            items[-1].get("table_h", 0) / 2,
            max([e[2] / 2 for e in items[-1].get("images", [])] + [0]),
        )
        fspace.append((fp - ht) * 25.4 / 72)
        if fspace[-1] < 5:
            errors.append(("页脚过近", i))
        if not all(
            it["x"] >= -0.1 and it["x"] + it["w"] <= c["width_mm"] * 72 / 25.4 + 0.16
            for it in items
        ):
            errors.append(("超出版心", i))
        if not a.any():
            blank.append(i)
    check = data.get("validation", {})
    marks = check.get("marks", {})
    if imgct != check.get("figures", 0):
        errors.append(("图数", imgct))
    for label in ("box", "blank", "slot"):
        if dec[label] != marks.get(label, 0):
            errors.append(("实绘数异常", label, dec[label], marks.get(label, 0)))
    if dec["dot"] != marks.get("points", 0):
        errors.append(("着重号实绘点数不符", dec["dot"], marks.get("points", 0)))
    for label in ("dot", "wave", "u"):
        if marks.get(label, 0) and not dec[label]:
            errors.append(("标线缺失", label))
    if minpt < 8.99 and mode == "class":
        errors.append(("疑有过小字号", minpt))
    cuts = [k for k, v in grp.items() if len(v) > 1]

    def minval(seq):
        return round(min(seq), 2) if seq else None

    stats = [
        idx,
        mode,
        len(p),
        len(lines),
        len(data["questions"]),
        len(src),
        int(src == stream),
        len(char),
        len(errors),
        len(cuts),
        len(footer),
        len(blank),
        orphans,
        round(float(np.min(margins)) * 25.4 / 300, 2),
        minval(gaps),
        len([a for a in gaps if a < 3]),
        len(gaps),
        len(data["warnings"]),
        imgct,
        tablecells,
        dec["box"],
        dec["blank"],
        dec["dot"],
        dec["u"],
        dec["wave"],
        minval(fspace),
        minval(othergap),
        round(minpt, 2),
        dec["slot"],
        max([max(abs(e[2]), abs(e[3])) for e in centers] or [0]),
    ]
    diagnostic = dict(
        校订记录=data["repair"],
        框字偏心600dpi=centers,
        组件实绘=dict(dec),
        统计=dict(zip(HEADER, stats)),
        异常=errors,
        未匹配=char,
        跨页题组=cuts,
        页码异常=footer,
        白页=blank,
        复核清单=data["warnings"],
        字体汉字计数=chcounts,
    )
    p.close()
    if not quiet:
        print(
            f.stem,
            mode,
            data["pages"],
            "页",
            len(lines),
            "行块",
            len(data["questions"]),
            "题",
            "异常",
            errors[:3],
            "未匹配行",
            len(char),
            "跨页组",
            cuts,
            "页码",
            footer,
            "短尾",
            orphans,
            "净空",
            minval(gaps),
        )
    return diagnostic if extended else stats


HEADER = "题源|模式|页数|行块|题数|净字符|结构稿与排版相符|PDF未匹配行|版面异常|跨页题组|页码异常|白页|少于两实字尾行|最小边白mm|投影最小行空mm|投影不足3mm行对|检查行对|复核提示|图数|单元格排出行数|实际框数|实际空线数|着重圆点|直线行段|波浪行段|最小页脚中心距mm|卷头最小净空mm|最小可检字号|带标号空数|最大框字偏差600dpi".split(
    "|"
)
