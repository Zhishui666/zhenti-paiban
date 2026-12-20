"""Second-pass checks for audience separation, attribution and native Word/PDF contents."""

import json
import re
from collections import defaultdict
from zipfile import ZipFile

from flow15 import answer_tag, inline, label, plain
from lxml import etree as ET
from source15 import BANNED, need
from verify import audit


def norm(s):
    return re.sub(r"[\s_]+", "", s)


def clean(s):
    return norm(plain(s))


def check_mapping(d, v):
    blocks = v["blocks"]
    mode = v["mode"]
    stems = [b["item"] for b in d["flow"] if b["kind"] == "stem"]
    public = defaultdict(list)
    private = defaultdict(list)
    for j, b in enumerate(blocks):
        if b.get("private"):
            need(mode != "student", "学生版出现教师内容")
            if b.get("answer_for"):
                private[b["answer_for"]].append(j)
            else:
                need(mode == "end" and b["kind"] == "answer_title", "未知教师段落")
        else:
            public[b["source"]].append(j)
            if "image_source" in b:
                public[b["image_source"]].append(j)
            need(not BANNED.search(plain(b["text"])), "学生段落出现教师标记")
    need(sorted(public) == list(range(len(d["flow"]))), "展示内容块缺失")
    actually = [
        blocks[j]["source"] for j in range(len(blocks)) if not blocks[j].get("private")
    ]
    need(actually == sorted(actually), "题目顺序错乱")
    for ix, b in enumerate(d["flow"]):
        expected = clean(inline(b.get("number", "") + b["text"]))
        if b["kind"] == "table":
            expected += "".join(clean(inline(c)) for row in b["rows"] for c in row)
        if b["kind"] == "image":
            target = blocks[public[ix][0]]
            pic = (
                target.get("aside")
                if b.get("composition") == "left_of_stem"
                else target["images"][0]
            )
            need(
                pic and pic.split(".")[0] == d["assets"][b["asset"]]["sha256"],
                "题图错位",
            )
            continue
        actual = "".join(clean(blocks[j]["text"]) for j in public[ix])
        if b["kind"] == "stem" and actual != expected:
            need(
                re.sub(r"（\d+(?:\.\d+)?分）$", "", actual) == expected,
                "题干被改动 " + b["id"],
            )
        else:
            need(expected == actual, "源文与展示文字不同 " + b["id"])
    if mode == "student":
        return
    need(list(private) == stems, "答案漏排或次序错误")
    last = {d["items"][i]["group"]: i for i in stems}
    if mode == "end":
        cut = max(j for arr in public.values() for j in arr) + 1
        need(
            blocks[cut]["kind"] == "answer_title" and blocks[cut]["force"],
            "卷末答案须独立起页",
        )
    for i in stems:
        v0 = d["items"][i]
        g = v0["group"]
        span = private[i]
        first = span[0]
        need(span == list(range(first, first + len(span))), "同题答案与解析被拆散")
        need(blocks[first]["kind"] == "solution", "答案标题缺失")
        if mode == "inline":
            j = max(
                j
                for j, b in enumerate(blocks)
                if not b.get("private") and b.get("item") == i
            )
            need(first == j + 1, "答案没有放在完整题目之后")
        want = label(v0) + answer_tag(v0) + clean(inline(v0["answer"]))
        if v0.get("analysis"):
            want += "解析" + clean(inline(v0["analysis"]))
        if i == last[g] and d["groups"][g].get("teacher_notes"):
            want += "本组补充" + clean(inline(d["groups"][g]["teacher_notes"]))
        imgs = []
        if i == last[g]:
            for record in d.get("teacher_supplements", []):
                if record["group"] == g:
                    want += "".join(
                        clean(inline(row["text"])) for row in record["blocks"]
                    )
                    if record.get("asset") is not None:
                        imgs.append(d["assets"][record["asset"]]["sha256"])
        need(
            imgs
            == [f.split(".")[0] for j in span for f in blocks[j].get("images", [])],
            "教师专用图缺失或错位",
        )
        need(
            norm(want) == "".join(clean(blocks[j]["text"]) for j in span),
            "答案或解析与原题不符 " + label(v0),
        )


def check_word(f, view):
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(f) as z:
        need(z.testzip() is None, "Word 压缩包损坏")
        need(
            not any(
                re.search("vbaProject|embeddings/|comments[0-9]*.xml", x)
                for x in z.namelist()
            ),
            "Word 含额外嵌入对象",
        )
        root = ET.fromstring(z.read("word/document.xml"))

        def xp(p):
            return root.xpath(p, namespaces=ns)

        text = "".join(xp("//w:t/text()"))
        need(not xp("//w:vanish|//w:del|//w:ins|//w:instrText"), "Word 含隐藏内容")
        expect = "".join(clean(b["text"]) for b in view["blocks"])
        need(norm(text) == expect, "Word 与所选版本的展示文字不一致")
        for xml in z.namelist():
            if re.fullmatch("word/(?:header|footer)\\d+.xml", xml):
                data = ET.fromstring(z.read(xml))
                lines = "".join(data.xpath("//w:t/text()", namespaces=ns))
                need(not BANNED.search(lines), "Word 页眉或页脚疑似泄漏答案")
        imgs = len(xp("//w:drawing"))
        need(imgs == view["validation"]["figures"], "Word 题图缺失")
        marks = view["validation"]["marks"]
        for name, expr in [
            ("points", '//w:em[@w:val="underDot"]'),
            ("box", "//w:bdr"),
            ("wave", '//w:u[@w:val="wave"]'),
        ]:
            need(len(xp(expr)) == marks.get(name, 0), "Word 标记与 DEX 不一致 " + name)
        need(
            len(xp('//w:u[@w:val="single"]'))
            >= sum(marks.get(k, 0) for k in ["u", "blank", "slot"]),
            "Word 空线丢失",
        )
        if view["mode"] == "end":
            rows = xp('//w:p[.//w:t="参考答案与解析"]')
            need(
                len(rows) == 1
                and rows[0].xpath("./w:pPr/w:pageBreakBefore", namespaces=ns),
                "Word 卷末未另起一页",
            )
    return dict(chars=len(expect), images=imgs)


def check_print(pdf, j, v):
    diag = audit(pdf, j, quiet=True, extended=True)
    stats = diag["统计"]
    for field in ["异常", "未匹配", "跨页题组", "页码异常", "白页", "复核清单"]:
        need(not diag[field], field + " " + str(diag[field][:4]))
    need(stats["少于两实字尾行"] == 0, "PDF 存在孤字尾行，请核对")
    layout = json.loads(pdf.with_suffix(".layout.json").read_text(encoding="utf8"))
    byblock = defaultdict(list)
    for l in layout["lines"]:
        for src in l.get("parts", [l["b"]]):
            byblock[src].append(l["page"])
    need(len(byblock) == len(v["blocks"]), "PDF 有段落未输出")
    answer_pages = []
    if v["mode"] != "student":
        for k, (a, b) in v["answer_spans"].items():
            answer_pages.append([min(byblock[a]), max(byblock[b])])
        if v["mode"] == "end":
            title = next(
                j for j, b in enumerate(v["blocks"]) if b["kind"] == "answer_title"
            )
            need(
                min(byblock[title]) == max(byblock[title - 1]) + 1
                and min(byblock[title]) == answer_pages[0][0],
                "卷末答案没有从新页开始",
            )
    return dict(
        pages=stats["页数"],
        lines=stats["行块"],
        errors=stats["版面异常"],
        unmatched=stats["PDF未匹配行"],
        min_gap_mm=stats["投影最小行空mm"],
        max_box_error_px_600=stats["最大框字偏差600dpi"],
        marks=diag["组件实绘"],
        images=stats["图数"],
        answer_pages=answer_pages,
    )


def check_student_pages(student, teacher, answer_page, top, foot):
    """Body pixels should agree at print resolution even when the badge and page counts differ."""
    import fitz

    scale = 300 / 72
    with fitz.open(student) as a, fitz.open(teacher) as b:
        need(len(a) + 1 == answer_page <= len(b), "卷末答案挤占试题页")
        mask = fitz.Rect(0, top - 16, a[0].rect.width, foot - 12)

        def pixels(page):
            return page.get_pixmap(
                matrix=fitz.Matrix(scale, scale),
                clip=mask,
                colorspace=fitz.csRGB,
                alpha=False,
            ).digest

        for j in range(len(a)):
            need(
                a[j].rect == b[j].rect and pixels(a[j]) == pixels(b[j]),
                f"第 {j + 1} 页试题正文与独立学生卷不同",
            )
        return {
            "equal": True,
            "pages": len(a),
            "dpi": 300,
            "body_y_pt": [round(mask.y0, 3), round(mask.y1, 3)],
        }
