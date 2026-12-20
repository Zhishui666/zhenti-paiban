"""Editable, flowing Word counterpart. The PDF is the coordinate master."""

import json
import re
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
from docx.enum.text import WD_UNDERLINE
from docx.oxml import OxmlElement as El
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from paper import Book, heads, pieces

labels = dict(
    table="表格",
    subject="科目",
    source="卷头",
    detail="考试信息",
    major="大题",
    sub="分项标题",
    label="材料号",
    guide="引导语",
    body="阅读正文",
    extra="补充材料",
    title="篇名",
    author="作者",
    verse="诗行",
    q="题干",
    opt="选项",
    subq="子问题",
    credit="出处",
    note="题注",
    breaks="断句",
    instruction="写作要求",
    fig="题图",
    tip="提示",
)
labels.update(
    solution="答案",
    explanation="解析",
    answer_body="答案正文",
    answer_title="答案标题",
    example_title="例文题名",
)
faces = {
    "song": "Songti SC",
    "bold": "Songti SC",
    "kai": "Kaiti SC",
    "hei": "Heiti SC",
    "latin": "Times New Roman",
}


def prop(par, what, value):
    node = El("w:" + what)
    node.set(qn("w:val"), str(value))
    par.append(node)
    return node


def setfont(item, f="song", size=12):
    item.font.name = faces["latin"]
    item.font.size = Pt(size)
    item.font.bold = f == "bold"
    rp = item._element.get_or_add_rPr()
    ff = rp.rFonts
    for n in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        ff.attrib.pop(qn("w:" + n), None)
    ff.set(qn("w:eastAsia"), faces[f])
    ff.set(qn("w:hint"), "eastAsia")


def create(src, dest, plan=None):
    from fonts import word_families

    faces.update(word_families())
    src = Path(src)
    data = json.loads(src.read_text(encoding="utf8"))
    bk = Book(data, "class", src.parent, plan)
    data = bk.doc
    bs = bk.bs
    d = Document()
    sec = d.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Mm(18)
    sec.left_margin = sec.right_margin = Mm(24.55)
    sec.bottom_margin = Mm(22)
    sec.footer_distance = Mm(12)
    sec.header_distance = Mm(8)
    for t in sec._sectPr.xpath("./w:docGrid"):
        t.getparent().remove(t)
    n = d.styles["Normal"]
    setfont(n)
    n.paragraph_format.space_after = Pt(0)
    n.paragraph_format.line_spacing = Pt(22.5)
    n.paragraph_format.widow_control = True
    for k, v in labels.items():
        st = d.styles.add_style("语文·" + v, WD_STYLE_TYPE.PARAGRAPH)
        st.base_style = n
        f, sz, _, ld, a0, a1, al, gap = bk.attrs(
            dict(kind=k, sec="lit" if k == "body" else "social", text="")
        )
        setfont(st, f, sz)
        pf = st.paragraph_format
        pf.line_spacing = Pt(ld)
        pf.left_indent = Pt(a1)
        pf.first_line_indent = Pt(a0 - a1)
        pf.space_before = Pt(gap)
        pf.keep_with_next = k in heads
        pf.keep_together = k not in (
            "body",
            "extra",
            "answer_body",
            "explanation",
            "solution",
        )
        pf.alignment = {"center": AL.CENTER, "left": AL.JUSTIFY, "right": AL.RIGHT}[al]
        if k in ("major", "sub"):
            prop(st._element.get_or_add_pPr(), "outlineLvl", 0 if k == "major" else 1)
    head = sec.header.paragraphs[0]
    head.alignment = AL.LEFT
    head.paragraph_format.line_spacing = Pt(12)
    r = head.add_run(data.get("tag", "练习卷") + "")
    setfont(r, "song", 9)
    foot = sec.footer.paragraphs[0]
    foot.style = d.styles["Normal"]
    foot.alignment = AL.CENTER
    foot.paragraph_format.line_spacing = Pt(17)
    for a in (data["subject"] + "试题第 ", "PAGE", " 页（共 ", "NUMPAGES", " 页）"):
        if a in ("PAGE", "NUMPAGES"):
            field = El("w:fldSimple")
            field.set(qn("w:instr"), a)
            foot._p.append(field)
        else:
            setfont(foot.add_run(a), "song", 12)
    props = d.core_properties
    props.title = data["title"]
    props.author = "真题排版"
    props.comments = ""
    prop(d.settings.element, "updateFields", "true")
    linemap = {}
    combo = {}
    skip = set()
    for l in bk.lines:
        linemap[l["b"]] = l
        if "parts" in l:
            combo[l["b"]] = l["parts"]
            skip.update(l["parts"][1:])

    def form(p, b, t=None):
        k = b["kind"]
        p.style = "语文·" + labels[k]
        f, sz, _, ld, a0, a1, al, gap = bk.attrs(b)
        pf = p.paragraph_format
        if (
            k == "body"
            and b.get("source_page")
            and any(
                l["kind"] == "body"
                and l["lead"] < 22
                and bk.bs[l["b"]].get("source_page") == b["source_page"]
                for l in bk.lines
            )
        ):
            ld = 21.0 if "⟦u" not in b["text"] else 21.65
        if any(tag in b["text"] for tag in ("⟦dot", "⟦sup", "⟦box", "⟦wave")):
            ld = max(ld, 26)
        pf.line_spacing = Pt(ld)
        pf.left_indent = Pt(a1)
        pf.first_line_indent = Pt(a0 - a1)
        pf.space_before = Pt(gap)
        if b.get("force"):
            pf.page_break_before = True
        if b.get("aside"):
            pf.first_line_indent = Pt(0)
            pf.left_indent = Pt(0)
        pr = p._p.get_or_add_pPr()
        for typ, val in [
            ("snapToGrid", "0"),
            ("autoSpaceDE", "0"),
            ("autoSpaceDN", "0"),
            ("kinsoku", "1"),
        ]:
            prop(pr, typ, val)
        if t is None:
            t = b["text"]
        if k == "breaks":
            pf.first_line_indent = Pt(0)
            pf.left_indent = Pt(0)
            p.alignment = AL.CENTER
            frames = [
                l for l in bk.lines if l["kind"] == "breaks" and bk.bs[l["b"]] is b
            ]
            if len(frames) == 2:
                pos = len(frames[0]["text"])
                chars = 0
                for ix, seg in enumerate(re.finditer("⟦box[|][A-Z]⟧|.", t)):
                    chars += 1
                    if chars == pos:
                        t = t[: seg.end()] + "\n" + t[seg.end() :]
                        break
        if k == "sub" and "（本题" in t and "⟦" not in t:
            t = t.replace("（本题", "⟦song|（本题") + "⟧"
        for m, g in pieces(t):
            if m == "dot":
                from components import gets_dot

                for ch in g:
                    r = p.add_run(ch)
                    setfont(r, f, sz)
                    if gets_dot(ch):
                        prop(r._r.get_or_add_rPr(), "em", "underDot")
                continue
            for chunk in re.split("(_{2,})", g):
                if not chunk:
                    continue
                blank = chunk.startswith("__")
                r = p.add_run(
                    "\u00a0" * (len(chunk) * 2)
                    if blank
                    else ("\u00a0" * 4 + chunk + "\u00a0" * 4)
                    if m == "slot"
                    else chunk
                )
                setfont(r, m if m in faces else f, sz)
                rp = r._r.get_or_add_rPr()
                if blank or m in ("u", "slot"):
                    r.underline = True
                elif m == "wave":
                    r.underline = WD_UNDERLINE.WAVY
                elif m == "sup":
                    r.font.superscript = True
                elif m == "box":
                    bd = prop(rp, "bdr", "single")
                    bd.set(qn("w:sz"), "5")
                    bd.set(qn("w:space"), "1")
        if k in ("solution", "explanation"):
            for run in p.runs:
                run.font.color.rgb = RGBColor.from_string(
                    "093B57" if k == "solution" else "303E46"
                )
            if p.runs and len(p.runs[0].text) < 16 and k == "solution":
                p.runs[0].bold = True
        return p

    for i, b in enumerate(bs):
        if i in skip:
            continue
        k = b["kind"]
        nxt = (
            bs[i + len(combo.get(i, [i]))]
            if i + len(combo.get(i, [i])) < len(bs)
            else {}
        )
        line = linemap[i]
        if b.get("aside"):
            tbl = d.add_table(rows=1, cols=2)
            tbl.autofit = False
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            prop(tbl.rows[0]._tr.get_or_add_trPr(), "cantSplit", "1")
            aw = b.get("aside_ratio", 22 / 159) * 159
            for n, wd in enumerate((aw + 5, 154 - aw)):
                cell = tbl.cell(0, n)
                tbl.columns[n].width = Mm(wd)
                cell.width = Mm(wd)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p1 = tbl.cell(0, 0).paragraphs[0]
            p1.paragraph_format.line_spacing = 1.0
            p1.add_run().add_picture(str(src.parent / b["aside"]), width=Mm(aw))
            p = form(tbl.cell(0, 1).paragraphs[0], b)
        elif k == "table":
            tbl = d.add_table(rows=len(b["grid"]), cols=len(b["weights"]))
            tbl.style = "Table Grid"
            tbl.autofit = False
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            for j, w in enumerate(line["col_widths"]):
                tbl.columns[j].width = Pt(w)
            for rn, row in enumerate(b["grid"]):
                prop(tbl.rows[rn]._tr.get_or_add_trPr(), "cantSplit", "1")
                for cn, txt in enumerate(row):
                    cell = tbl.cell(rn, cn)
                    cell.width = Pt(line["col_widths"][cn])
                    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                    p = form(
                        cell.paragraphs[0], dict(kind="detail", sec=b["sec"], text=txt)
                    )
                    p.paragraph_format.keep_with_next = rn < len(b["grid"]) - 1
                    if rn == 0:
                        for run in p.runs:
                            run.bold = True
            continue
        elif k == "fig":
            p = d.add_paragraph(style="语文·题图")
            p.paragraph_format.line_spacing = 1.0
            p.alignment = {"center": AL.CENTER, "left": AL.LEFT, "right": AL.RIGHT}[
                b.get("align", "center")
            ]
            for j, (img, w, h) in enumerate(line["images"]):
                if j:
                    p.add_run("　")
                shape = p.add_run().add_picture(str(src.parent / img), width=Pt(w))
                shape._inline.docPr.set("descr", b.get("alt", ""))
        elif i in combo:
            p = form(d.add_paragraph(), b, "\t".join(bs[j]["text"] for j in combo[i]))
            p.alignment = AL.LEFT
            p.paragraph_format.left_indent = Pt(24)
            p.paragraph_format.first_line_indent = Pt(0)
            for j in range(1, len(combo[i])):
                p.paragraph_format.tab_stops.add_tab_stop(
                    Pt(24 + 425 * j / len(combo[i]))
                )
        else:
            p = form(d.add_paragraph(), b)
        if b.get("force"):
            p.paragraph_format.page_break_before = True
        if (
            b.get("after_question")
            or (
                line["group"]
                and i + len(combo.get(i, [i])) in linemap
                and linemap[i + len(combo.get(i, [i]))]["group"] == line["group"]
            )
            or b.get("pair")
            or nxt.get("kind") in ("credit", "note", "fig", "table", "breaks")
            or (k in heads)
        ):
            p.paragraph_format.keep_with_next = True
    d.save(dest)
