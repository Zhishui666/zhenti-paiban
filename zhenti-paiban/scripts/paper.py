"""A Chinese exam compositor. Input is semantic, not a facsimile or page image."""

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from fonts import fonts
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics as pm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parent
W, H = A4
CLOSE = set("，。！？：；、）］】〕〉》”’」』〗％%~～,.!?:;)]}…—·/／")
OPEN = set("（［【〔〈《“‘「『〖([{～·/／")
heads = {
    "major",
    "sub",
    "guide",
    "label",
    "title",
    "author",
    "subject",
    "source",
    "detail",
    "tip",
    "answer_title",
    "example_title",
}
bodylike = {"body", "extra", "verse", "breaks"}
theme = {
    "song": "华文宋体",
    "kai": "华文楷体",
    "hei": "黑体",
    "bold": "宋粗",
    "latin": "西文",
}


def register():
    cand = fonts()
    for key, name in theme.items():
        if key in pm.getRegisteredFontNames():
            continue
        if name not in cand:
            raise RuntimeError(f"缺字体 {name}，请在 fonts.py 配置有使用权的本地字体。")
        path, index = cand[name]
        pm.registerFont(TTFont(key, path, subfontIndex=index))


@lru_cache(None)
def face(key, c):
    for k in dict.fromkeys([key, "song", "hei", "kai", "latin"]):
        if ord(c) in pm.getFont(k).face.charWidths:
            return k
    raise ValueError("缺字 " + c + f" U+{ord(c):04X}")


def plain(t):
    return re.sub(r"⟦\w+\|([^⟧]*)⟧", r"\1", t)


def only(s):
    return re.sub(r"[\s_]+", "", s)


from components import STIFF, centered, events, paint, pieces, token_shape

SYLLABLE = r"[a-zA-ZāáǎàēéěèīíǐìōóǒòūúǔùüǖǘǚǜńňǹḿĀÁǍÀĒÉĚÈĪÍǏÌŌÓǑÒŪÚǓÙÜǕǗǙǛ]+"


def latin(t):
    return re.fullmatch(SYLLABLE, t)


def isnum(t):
    return (t.isascii() and t.isalnum()) or bool(latin(t))


def boundary(prev, nxt):
    if prev.get("bind"):
        return False
    a, b = prev["t"][-1], nxt["t"][0]
    if (
        b in CLOSE
        and nxt["t"] not in ("——", "……", "…………")
        or a in OPEN
        or prev["m"] == "box"
        or nxt["m"] in ("box", "sup")
    ):
        return False
    if a in "①②③④⑤⑥⑦⑧⑨⑩" and prev["m"] not in ("sup", "slot"):
        return False
    if isnum(a) and (isnum(b) or b in "分年月日时秒页卷人磅字个米℃"):
        return False
    if a in "第" and b.isdigit():
        return False
    return True


def tag(tok):
    return "".join(t["t"] for t in tok)


class Book:
    def __init__(self, doc, mode, folder, plan=None):
        register()
        self.raw = doc
        self.plan = None
        self.trail = doc["edits"]
        self.cfg = json.loads((ROOT / "settings.json").read_text(encoding="utf8"))[mode]
        self.mode = mode
        self.doc = doc
        self.numbers = doc["numbers"]
        self.folder = Path(folder)
        self.size = self.cfg["font"]
        self.width = self.cfg["width_mm"] * mm
        self.left = (W - self.width) / 2
        self.em = self.width / 38
        self.top = self.cfg["top_center_mm"] * mm
        self.foot = self.cfg["footer_mm"] * mm
        self.maxh = (
            self.foot - self.top - (1.34 if mode == "match" else 1.8) * self.size
        )
        self.validation = doc["validation"]
        self.warn = []
        self.fallback = Counter()
        self.bs = doc["blocks"]
        for block in self.bs:
            for ch in set(plain(block["text"])):
                if not ch.isspace() and not ch.isascii() and ch != "・":
                    face("song", ch)
        self.lines = []
        self.make()
        self.layout()

    def attrs(self, b):
        k, s, t = b["kind"], b["sec"], b["text"]
        n = self.size
        em = self.em
        unit = em
        f = (
            "kai"
            if k in bodylike
            else "hei"
            if k in ["major", "label", "subject"]
            else "bold"
            if k == "sub"
            else "song"
        )
        if k == "note":
            n = self.cfg["aux"]
            unit = n
        if k == "subject":
            n = self.cfg["size_title"]
            unit = n
        if k == "title":
            n += 1.3
            unit = n
        if k == "source":
            n = max(n, 12)
            unit = n
        if k == "detail":
            n = self.size
            unit = n
        if k in ("subq", "credit", "instruction"):
            f = "song"
        if k == "body" and self.mode == "class" and s in ("social", "lang"):
            f = "song"
        if k == "title":
            f = "song"
        pitch = self.cfg["lines"][
            "social_q" if s == "social" and k in ("q", "opt", "extra", "subq") else s
        ]
        a0 = a1 = 0
        align = "left"
        extra = 0
        if k in (
            "body",
            "guide",
            "label",
            "sub",
            "subq",
            "note",
            "breaks",
            "instruction",
            "extra",
            "tip",
        ):
            a0 = em * 2
        if k == "subq":
            a1 = em * (3 if t.startswith(tuple("①②③④⑤")) else 3.7)
        if b.get("aside"):
            a0 = 0
            a1 = em
        if k == "opt":
            a0 = 1.5 * em if s == "social" else 2 * em
            a1 = a0 + 1.55 * em
        if k == "q":
            a1 = 2 * em
        if k in ("subject", "source", "detail", "title", "author", "verse"):
            align = "center"
        if k == "credit":
            align = "right"
            a0 = 0
        if k == "subject":
            pitch = 35
            extra = 2
        if k == "source":
            pitch = 23
        if k == "detail":
            pitch = 24
        if k == "major":
            extra = 7
        if k == "sub":
            extra = 4
        if k == "label":
            extra = 1.2
        if k == "title":
            extra = 2
        if k == "q":
            extra = 1.15 if self.mode == "class" else 0
        if k == "note":
            pitch = max(n + 9, pitch - 1)
        if k == "breaks":
            pitch += 2
        if k == "subject":
            n = max(13, min(18, 435 / max(1, len(plain(t)))))
            unit = n
            pitch = n + 12
        if k == "source":
            f = "bold"
            n = 14
            unit = n
            pitch = 26
        if k == "answer_title":
            f = "hei"
            n = 17
            unit = n
            pitch = 33
            align = "center"
        if k == "example_title":
            f = "bold"
            n = 13
            unit = n
            pitch = 26
            align = "center"
        if k == "solution":
            n = 11.5
            unit = n
            pitch = 22.5
            extra = 6
            a1 = 2 * em
        if k in ("explanation", "answer_body"):
            n = 11 if k == "explanation" else 11.5
            unit = n
            pitch = 21.5 if k == "explanation" else 22
            a0 = 2 * unit
        if k == "major":
            pitch = 24
        return f, n, unit, pitch, a0, a1, align, extra

    def tokens(self, b):
        k = b["kind"]
        f, n, unit, *_ = self.attrs(b)
        out = []
        t = b["text"]
        if k == "sub" and "（本题" in t and "⟦" not in t:
            t = t.replace("（本题", "⟦song|（本题") + "⟧"
        if self.mode == "match" and k not in (
            "note",
            "subject",
            "source",
            "title",
            "detail",
        ):
            unit = n
        for run, (m, st) in enumerate(pieces(t)):
            for g in (
                list(st)
                if m == "dot"
                else re.findall(
                    r"_+|[—]{2,}|…{2,}|[0-9]+(?:[./:–～-][0-9]+)*|" + SYLLABLE + r"|.",
                    st,
                )
            ):
                sty = m
                ff = m if m in ("kai", "song", "bold") else f
                sz = n
                u = unit
                if m == "sup":
                    sz = max(9, n * 0.67) if self.mode == "class" else n * 0.67
                    u = sz
                custom = token_shape(m, g, n, self.em, self.mode, f)
                if custom:
                    ff, wid, sz, sty = custom
                elif (
                    not g.isascii()
                    and g[0].isascii()
                    and g[0].isdigit()
                    and any(x in g for x in ("～", "–"))
                ):
                    wid = sum(u * (0.5 if c.isdigit() else 1) for c in g)
                elif (
                    latin(g)
                    and not g.isascii()
                    and all(ord(x) in pm.getFont("latin").face.charWidths for x in g)
                ):
                    ff = "latin"
                    wid = pm.stringWidth(g, ff, sz)
                elif g.isascii():
                    if g.isalnum() or g in ".,!?:;()-'":
                        ff = "latin"
                    if g == " ":
                        wid = 0.48 * u
                    elif g == "\t":
                        wid = u
                    elif g.isdigit():
                        wid = 0.5 * u * len(g)
                    else:
                        wid = pm.stringWidth(g, ff, sz)
                elif g in "ⅠⅡⅢⅣⅤ":
                    wid = 0.84 * u
                else:
                    wid = u * len(g)
                if g == "　":
                    wid = u
                if self.mode == "match" and g == "-" and k in bodylike:
                    wid = 0.55 * u
                if g in "“‘”’":
                    wid = 0.69 * u
                if g == "・":
                    if not self.fallback.get(("symbol", "middle-dot", "・")):
                        self.warn.append(
                            "缺少 U+30FB，日本中点按中文间隔号居中绘制，源文保留"
                        )
                    self.fallback["symbol", "middle-dot", "・"] += 1
                if g in "（〔《“‘" and not out:
                    wid = 0.60 * u
                if (
                    out
                    and out[-1]["t"] in "，。、；：！？）》"
                    and g in "）】》”’，。！？、；："
                ):
                    out[-1]["w"] *= 0.68
                if g in "《（“‘" and out and out[-1]["t"] in "，。：；、》":
                    out[-1]["w"] *= 0.72
                if self.mode == "match" and k in bodylike:
                    if g in "“‘" and not out:
                        wid = u
                    if g in "“‘" and out and out[-1]["t"] in "，。：；、》":
                        wid = 0.78 * u
                    if g in "”’" and out and out[-1]["t"] in "，。、；：！？）》":
                        wid = 0.82 * u
                out.append(
                    dict(t=g, w=wid, f=ff, n=sz, m=sty, run=run, lit=b["sec"] == "lit")
                )
        if k in ("solution", "explanation") and (
            k == "solution" or t.startswith(("解析　", "本组补充　"))
        ):
            for tok in out:
                if tok["f"] == "song":
                    tok["f"] = "bold"
                if tok["t"] == "　" and (k != "solution" or tok.get("second")):
                    break
                if k == "solution" and tok["t"] == "　":
                    idx = out.index(tok)
                    for later in out[idx + 1 :]:
                        if later["t"] == "　":
                            later["second"] = True
                            break
        return out

    def grid(self, b, ix):
        rows = b["grid"]
        weights = b["weights"]
        orig = self.width
        n = len(weights)
        if (
            not rows
            or n < 1
            or n > 7
            or any(len(r) != n for r in rows)
            or any(not x > 0 for x in weights)
            or "".join(map("".join, rows)) != b["text"]
        ):
            raise ValueError("表格的行列或文字校验失败")
        w = [orig * x / sum(weights) for x in weights]
        minimum = [
            max(
                self.em * 3.8,
                max(
                    (
                        sum(
                            v["w"]
                            for v in self.tokens(
                                dict(kind="detail", sec=b["sec"], text=t)
                            )
                        )
                        + 10
                        if "_" in t
                        else 0
                    )
                    for t in col
                ),
            )
            for col in zip(*rows)
        ]
        for j in range(n):
            if w[j] < minimum[j]:
                residual = [max(0, x - y) for x, y in zip(w, minimum)]
                amt = minimum[j] - w[j]
                if sum(residual) < amt:
                    raise ValueError("表格太宽，请减少列数或将横线改为短空")
                for k in range(n):
                    w[k] -= amt * residual[k] / sum(residual)
                w[j] = minimum[j]
        cells = []
        top = 0
        line_h = 22.5 if self.mode == "class" else 18
        try:
            for row_no, row in enumerate(rows):
                cols = []
                for j, t in enumerate(row):
                    self.width = w[j] - 8
                    z = (
                        self.compose(dict(kind="detail", text=t, sec=b["sec"]), ix)
                        if t
                        else []
                    )
                    if row_no == 0:
                        for ln in z:
                            for tok in ln["tokens"]:
                                if tok["f"] == "song":
                                    tok["f"] = "bold"
                    cols.append(z)
                h = max(1, max(map(len, cols))) * line_h + 6
                x = 0
                for j, col in enumerate(cols):
                    y = top + (h - (len(col) - 1) * line_h) / 2
                    cells.append(
                        dict(
                            x=x,
                            y=top,
                            w=w[j],
                            h=h,
                            lines=[
                                dict(
                                    x=x + 4 + r["x"],
                                    y=y + k * line_h,
                                    tokens=r["tokens"],
                                    text=r["text"],
                                )
                                for k, r in enumerate(col)
                            ],
                        )
                    )
                    x += w[j]
                top += h
        finally:
            self.width = orig
        if top > self.maxh - 20:
            raise ValueError("整表超过页面，需要拆分并重列标题")
        return [
            dict(
                tokens=[],
                text=plain(b["text"]),
                x=0,
                w=orig,
                lead=top + 10,
                gap=1,
                cells=cells,
                table_h=top,
                col_widths=w,
                pieces=[l["text"] for c in cells for l in c["lines"]],
            )
        ]

    def compose(self, b, ix):
        k = b["kind"]
        f, n, u, lead, first, rest, al, gap = self.attrs(b)
        if k == "table":
            return self.grid(b, ix)
        if k == "fig":
            images = []
            for file in b["images"]:
                with Image.open(self.folder / file) as im:
                    w, h = im.size
                fac = self.width * b.get("ratio", 0.5) / w
                if h * fac > self.maxh - 65:
                    raise ValueError("题图高于一页，请核对原图比例后缩小")
                images.append((file, w * fac, h * fac))
            h = max(e[2] for e in images) + 12
            return [
                dict(
                    tokens=[], text="", x=0, w=self.width, lead=h, gap=1, images=images
                )
            ]
        tokens = self.tokens(b)
        part = []
        i = 0
        if "fixed_cells" in b:
            # A block-specific grid, with full-width punctuation and no line-end overhang.
            cols = b["fixed_cells"]
            if (
                k not in ("body", "extra")
                or type(cols) != int
                or not 24 <= cols <= 38
                or b.get("aside")
            ):
                raise ValueError("固定格适用于无环绕图的正文或补充材料，限 24 至 38 格")
            for z in tokens:
                if (
                    z["m"] not in ("", "u", "wave", "dot", "kai", "song", "bold")
                    or z["t"].isascii()
                ):
                    raise ValueError("固定格仅用于纯全角段落，不接受半角、填空或注码")
                z["w"] = self.em * len(z["t"])
            while i < len(tokens):
                left = 2 if not part else 0
                used = left
                j = i
                last = None
                while j < len(tokens) and used + len(tokens[j]["t"]) <= cols:
                    used += len(tokens[j]["t"])
                    if j + 1 == len(tokens) or boundary(tokens[j], tokens[j + 1]):
                        last = j + 1
                    j += 1
                if not last:
                    raise ValueError("固定格禁则无法断行")
                ln = tokens[i:last]
                i = last
                real_lead = (
                    max(lead, 26)
                    if self.mode == "class"
                    and any(z["m"] in ("dot", "wave", "u") for z in ln)
                    else lead
                )
                part.append(
                    dict(
                        tokens=ln,
                        text=tag(ln),
                        x=left * self.em,
                        w=sum(z["w"] for z in ln),
                        lead=real_lead,
                        gap=gap if not part else 0,
                        grid_cells=cols,
                    )
                )
            return part
        # Paired quotations in recitation are one semantic answer group when shorter than half a line.
        if k == "subq":
            for j in range(1, len(tokens) - 1):
                if (
                    tokens[j]["t"] in ("，", "、")
                    and tokens[j - 1]["m"] == tokens[j + 1]["m"] == "blank"
                    and tokens[j - 1]["w"] + tokens[j + 1]["w"] < self.width * 0.6
                ):
                    tokens[j]["bind"] = True
        if k == "breaks":
            full = sum(t["w"] for t in tokens)
            if full <= self.width and full > self.width - first:
                first = rest = 0
                al = "center"
            elif full > self.width:
                first = rest = 1.5 * self.em
        pad = (
            (
                b.get("aside_ratio", 5.55 * self.em / self.width) * self.width
                + 1.05 * self.em
            )
            if b.get("aside")
            else 0
        )
        while i < len(tokens):
            ind = first if not part else rest
            cap = self.width - ind - pad
            j = i
            length = 0
            last = None
            punc = 0
            while j < len(tokens):
                tok = tokens[j]
                length += tok["w"]
                hang = 0.47 * tok["w"] if tok["t"] in "，。、；：！？）》" else 0
                allowance = min(0.72 * u, cap * 0.023)
                if self.mode == "match":
                    allowance = min(
                        max(0.24, 0.46 * punc if hang else 0) * u, 1.4 * u, cap * 0.054
                    )
                if (
                    self.mode == "match"
                    and k in bodylike
                    and hang
                    and j == len(tokens) - 1
                    and punc >= 2
                    and j - i >= 28
                ):
                    allowance = max(allowance, min(0.46 * punc + 0.85, 1.8) * u)
                if (
                    self.mode == "match"
                    and k in bodylike
                    and j == len(tokens) - 2
                    and tokens[-1]["t"] in "，。！？；："
                    and punc >= 2
                    and j - i >= 28
                ):
                    allowance = max(allowance, min(0.46 * punc + 0.36, 1.33) * u)
                # Continued full lines of dialogue may borrow a fraction of a cell from punctuation;
                # do not append a new word after a natural line-ending punctuation mark.
                if (
                    self.mode == "match"
                    and k in bodylike
                    and i > 0
                    and j > i
                    and tokens[j - 1]["t"] not in CLOSE
                    and any(t["t"] == "：" for t in tokens[i:j])
                ):
                    allowance = max(allowance, min(0.85, 0.20 * punc) * u)
                if length - hang > cap + 0.001 and (
                    length - hang - cap > allowance or j - i < 12
                ):
                    break
                if tok["t"] in "，。、；：！？" and tok["w"] > 0.80 * u:
                    punc += 1
                if j == len(tokens) - 1 or (
                    boundary(tok, tokens[j + 1]) and tok["t"].strip()
                ):
                    last = j + 1
                j += 1
            if last is None or last == i:
                raise ValueError(
                    "无法断行，检查超长数字或链接 " + tag(tokens[i : i + 6])[:24]
                )
            j = last
            if (
                k == "breaks"
                and not part
                and j < len(tokens)
                and sum(t["w"] for t in tokens) < cap * 1.78
            ):
                cuts = [
                    q
                    for q in range(2, j + 1)
                    if boundary(tokens[q - 1], tokens[q])
                    and sum(t["w"] for t in tokens[q:]) <= cap
                ]
                if cuts:
                    j = min(
                        cuts,
                        key=lambda q: abs(sum(t["w"] for t in tokens[:q]) - full / 2),
                    )

            def thin(at):
                tail = tokens[at:]
                if self.mode == "match":
                    return (
                        sum(t["w"] for t in tail) < 2.7 * u
                        or len(re.sub("[^一-鿿a-zA-Z0-9_]", "", tag(tail))) < 2
                    )
                return (
                    len(re.sub("[^一-鿿a-zA-Z0-9_]", "", tag(tail))) < 2
                    or sum(t["w"] for t in tail) < 4.8 * u
                    or (
                        len(tail) < 9
                        and sum(
                            len(t["t"]) for t in tail if t["t"][0] not in CLOSE | OPEN
                        )
                        < 4
                    )
                )

            if j < len(tokens) and thin(j):
                for x in range(j - 1, max(i + 1, j - 9), -1):
                    if (
                        boundary(tokens[x - 1], tokens[x])
                        and tokens[x]["t"].strip()
                        and not thin(x)
                    ):
                        j = x
                        break
            while j < len(tokens) and tokens[j]["t"] in (" ", "\t"):
                j += 1
            ln = tokens[i:j]
            i = j
            while ln and ln[0]["t"] == " ":
                ln = ln[1:]
            while ln and ln[-1]["t"] == " ":
                ln = ln[:-1]
            if not ln:
                continue
            if ln[-1]["t"] in "，。、；：！？）》":
                ln[-1]["w"] *= 0.53
            wd = sum(t["w"] for t in ln)
            delta = cap - wd
            if self.mode == "match" and delta < 0:
                movable = [
                    v
                    for v in ln[:-1]
                    if v["t"] in "，。、；：！？" and v["w"] > 0.8 * u
                ]
                if movable:
                    change = max(-0.46 * u, delta / len(movable))
                    for v in movable:
                        v["w"] += change
                    wd = sum(t["w"] for t in ln)
                    delta = cap - wd
            if delta < 0 or (i < len(tokens) and al == "left" and delta < cap * 0.12):
                if len(ln) > 1:
                    movable = [item for item in ln[:-1] if item["m"] not in STIFF]
                    delta = max(-0.65, min(1.05, delta / max(1, len(movable))))
                    for item in movable:
                        item["w"] += delta
                    wd = sum(t["w"] for t in ln)
            if wd > cap + 0.1:
                raise ValueError("超出版心 " + tag(ln)[:15] + str((wd, cap)))
            x = (
                ind + pad
                if al == "left"
                else pad + (cap - wd) * (1 if al == "right" else 0.5)
            )
            part.append(
                dict(
                    tokens=ln,
                    text=tag(ln),
                    x=x,
                    w=wd,
                    lead=lead,
                    gap=gap if not part else 0,
                )
            )
        if self.mode == "class":
            for l in part:
                if any(
                    t["m"] in ("wave", "sup", "u", "dot", "box", "slot")
                    for t in l["tokens"]
                ):
                    l["lead"] = max(
                        l["lead"],
                        26
                        if any(
                            t["m"] in ("dot", "sup", "wave", "u") for t in l["tokens"]
                        )
                        else 25,
                    )
        if b.get("aside"):
            with Image.open(self.folder / b["aside"]) as im:
                w, h = im.size
            fw = b.get("aside_ratio", 5.55 * self.em / self.width) * self.width
            fh = fw * h / w
            if fh > self.em * 15:
                raise ValueError("左图过高，改用独立图")
            off = max(0, (fh + 6 - len(part) * lead) / 2)
            part[0].update(aside=(b["aside"], fw, fh), offset=off)
            part[0]["gap"] += off
            part[-1]["bottom"] = off
        return part

    def make(self):
        group = None
        num = 0
        for ix, b in enumerate(self.bs):
            k = b["kind"]
            lines = self.compose(b, ix)
            if k == "q" and re.match("([0-9]+)", b["text"]):
                num = int(re.match("([0-9]+)", b["text"])[1])
                group = "q" + str(num)
            if k in (
                "major",
                "sub",
                "guide",
                "label",
                "title",
                "author",
                "verse",
                "subject",
                "source",
                "detail",
            ):
                group = None
            if b["sec"] == "essay":
                group = "essay"
            if k == "body" and b["sec"] != "essay":
                group = None
            for i, l in enumerate(lines):
                l.update(
                    b=ix,
                    kind=k,
                    force=(i == 0 and bool(b.get("force"))),
                    sec=b["sec"],
                    index=i,
                    total=len(lines),
                    group=b.get("group", group),
                    number=num if group else 0,
                )
                self.lines.append(l)
        if not self.lines:
            raise ValueError("没有可排的文字")
        # Uniform choice rows. Use four equal columns for short choices or two for medium ones.
        compact = []
        i = 0
        while i < len(self.lines):
            g = self.lines[i : i + 4]
            if len(g) == 4 and all(
                z["kind"] == "opt"
                and not z["force"]
                and z["total"] == 1
                and z["group"] == g[0]["group"]
                and z["text"].startswith(ch)
                for z, ch in zip(g, "ABCD")
            ):
                avail = self.width - 2 * self.em
                maxw = max(z["w"] for z in g)
                cols = (
                    4
                    if maxw <= avail / 4 - self.em
                    else 2
                    if maxw <= avail / 2 - self.em * 0.8
                    else 1
                )
                if cols > 1:
                    for j in range(0, 4, cols):
                        xx = 2 * self.em
                        stride = avail / cols
                        row = g[j : j + cols]
                        combined = []
                        for item in row:
                            combined.extend(item["tokens"])
                            if item != row[-1]:
                                combined.append(
                                    dict(
                                        t=" ",
                                        w=stride - item["w"],
                                        f="song",
                                        m="gap",
                                        n=self.size,
                                    )
                                )
                        compact.append(
                            dict(
                                row[0],
                                text=tag(combined),
                                tokens=combined,
                                x=xx,
                                w=sum(tok["w"] for tok in combined),
                                columns=cols,
                                parts=[z["b"] for z in row],
                            )
                        )
                    i += 4
                    continue
            compact.append(g[0])
            i += 1
        self.lines = compact

    def layout(self):
        ls = self.lines
        N = len(ls)
        m = self.maxh
        # If the source has page anchors, allow up to half a point of leading
        # adjustment on unmarked body lines. Each resulting gap is checked in print.
        anchors = [0] + [j for j, l in enumerate(ls) if j and l.get("force")] + [N]
        for a, b in zip(anchors, anchors[1:]):
            lines = ls[a:b]
            used = (
                sum(l["lead"] + l["gap"] + l.get("bottom", 0) for l in lines)
                - lines[0]["gap"]
                - min(lines[0]["lead"] / 2, 16)
            )
            free = [
                l for l in lines[1:] if l["kind"] == "body" and 22 <= l["lead"] <= 23
            ]
            if free and 0 < used - m <= len(free) * 0.5:
                for l in free:
                    l["lead"] -= min(0.5, (used - m + 0.1) / len(free))
        for l in ls:
            l["step"] = l["lead"] + l["gap"] + l.get("bottom", 0)
        heights = Counter()
        for l in ls:
            if l["group"]:
                heights[l["group"]] += l["step"]

        def cost(j):
            if j == N:
                return 0
            prev, nxt = ls[j - 1], ls[j]
            if nxt.get("force"):
                return 0
            if (
                prev["group"]
                and prev["group"] == nxt["group"]
                and (
                    heights[prev["group"]] <= m - 10
                    or prev["group"] == "essay"
                    or self.doc.get("rules", {}).get("keep_all_groups")
                )
            ):
                return 1e8
            if prev["b"] == nxt["b"]:
                if prev["index"] == 0 or nxt["index"] == nxt["total"] - 1:
                    return 1e8
                if (
                    prev["kind"]
                    not in ("body", "extra", "answer_body", "explanation", "solution")
                    and prev["total"] * prev["lead"] < m - 2
                ):
                    return 1e8
                return 52
            if prev["kind"] in heads or self.bs[prev["b"]].get("pair"):
                return 1e8
            if nxt["kind"] in ("credit", "note", "author", "fig", "table", "breaks"):
                return 1e8
            if prev["group"] and prev["group"] == nxt["group"]:
                if heights[prev["group"]] <= m - 10:
                    return 1e8
                if nxt["kind"] in ("subq", "q"):
                    return 250
                return 1e8
            if nxt["kind"] == "opt":
                return 1e8
            if nxt["kind"] == "solution" and self.doc["mode"] == "inline":
                return 145
            if nxt["kind"] == "solution":
                return 0
            if nxt["kind"] in ("major", "sub"):
                return 0
            return 8

        best = [1e30] * (N + 1)
        best[N] = 0
        nxts = {}
        for i in range(N - 1, -1, -1):
            # top of page anchors the centre of first line; no excess paragraph space at the top
            used = -ls[i]["gap"] - min(ls[i]["lead"] / 2, 16) + ls[i].get("offset", 0)
            for j in range(i + 1, N + 1):
                if j > i + 1 and ls[j - 1].get("force"):
                    break
                used += ls[j - 1]["step"]
                if used > m + 0.01:
                    break
                waste = (m - used) / self.size
                v = (
                    best[j]
                    + cost(j)
                    + 420
                    + waste * waste * (0.025 if (j == N or ls[j].get("force")) else 1)
                )
                if v < best[i]:
                    best[i] = v
                    nxts[i] = j
        if best[0] >= 1e8:
            raise ValueError("无法无损分页，请拆分超长题组或检查不可断开的段落。")
        start = 0
        self.pages = []
        while start < N:
            stop = nxts[start]
            page = ls[start:stop]
            self.pages.append(page)
            pos = (
                self.top
                - min(page[0]["lead"] / 2, 16)
                - page[0]["gap"]
                + page[0].get("offset", 0)
            )
            for l in page:
                pos += l["gap"]
                l.update(y=pos + l["lead"] / 2, page=len(self.pages))
                pos += l["lead"] + l.get("bottom", 0)
            start = stop

    def draw_tokens(self, c, items, x, center):
        y = H - center
        ev = events(items, x, center, self.size, self.mode)
        if getattr(self, "tracing", False):
            self.events.extend([dict(e, page=c.getPageNumber()) for e in ev])
        special = iter(e for e in ev if e["kind"] in ("slot", "box"))
        for t in items:
            n, f, g, m, w = t["n"], t["f"], t["t"], t["m"], t["w"]
            if m in ("slot", "box"):
                e = next(special)
                centered(
                    c,
                    g,
                    f,
                    n,
                    e["x"] + e["w"] / 2,
                    e["y"] - (n * 0.49 if m == "slot" else 0),
                )
            elif m == "blank":
                pass
            elif not g.isspace():
                if g == "・":
                    c.circle(x + w / 2, y, n * 0.07, fill=1, stroke=0)
                elif g[0].isascii() and g[0].isdigit() and not g.isascii():
                    xx = x
                    weight = sum(0.5 if v.isdigit() else 1 for v in g)
                    for v in g:
                        part = w * (0.5 if v.isdigit() else 1) / weight
                        ff = "latin" if v.isdigit() else face(f, v)
                        c.setFont(ff, n)
                        c.drawString(
                            xx + (part - pm.stringWidth(v, ff, n)) / 2, y - n * 0.33, v
                        )
                        xx += part
                elif (g.isascii() or f == "latin" and latin(g)) and m != "box":
                    ff = f
                    actual = pm.stringWidth(g, ff, n)
                    if len(g) > 1 and actual > w + 0.7:
                        c.saveState()
                        c.translate(x, y)
                        c.scale(w / actual, 1)
                        c.setFont(ff, n)
                        c.drawString(0, -n * 0.325, g)
                        c.restoreState()
                    else:
                        c.setFont(ff, n)
                        c.drawString(
                            x + (w - actual) * 0.5,
                            y - n * 0.33 + (self.size * 0.32 if m == "sup" else 0),
                            g,
                        )
                else:
                    xx = x
                    for letter in g:
                        ff = face(f, letter)
                        if f != ff:
                            self.fallback[(f, ff, letter)] += 1
                        actual = pm.stringWidth(letter, ff, n)
                        adj = (w / len(g) - actual) / 2
                        if letter in "（〔《“‘":
                            adj = min(0, w - actual)
                        if letter in "，：；。、！？”’）》】":
                            adj = max(0, adj)
                        c.setFont(ff, n)
                        c.drawString(
                            xx + adj,
                            y
                            - n
                            * (
                                0.33
                                if ff == "latin"
                                else (
                                    (0.316 if t.get("lit") else 0.303)
                                    if ff == "kai" and self.mode == "match"
                                    else 0.36
                                )
                            )
                            + (self.size * 0.32 if m == "sup" else 0),
                            letter,
                        )
                        xx += w / len(g)
            x += w
        if ev:
            c.saveState()
            paint(c, ev, draw_text=False)
            c.restoreState()

    def save(self, file, trace=True, stage=False):
        self.tracing = trace
        self.events = []
        edition = self.doc["tag"]
        badge = edition if stage else edition + "　校样"
        c = Canvas(str(file), pagesize=A4, pageCompression=1, invariant=1)
        c.setTitle(self.doc["title"] + " · " + edition)
        c.setAuthor("真题排版")
        for idx, page in enumerate(self.pages):
            c.setFillGray(0)
            c.setStrokeGray(0)
            for l in page:
                x = self.left + l["x"]
                h = l["y"]
                if l["kind"] in ("major", "sub", "answer_title") and l["index"] == 0:
                    dest = "s" + str(l["b"])
                    c.bookmarkHorizontalAbsolute(dest, H - h + 16)
                    c.addOutlineEntry(plain(self.bs[l["b"]]["text"]), dest, 0)
                if "cells" in l:
                    top = h - l["table_h"] / 2
                    c.setLineWidth(0.45)
                    for box in l["cells"]:
                        c.rect(
                            self.left + box["x"],
                            H - top - box["y"] - box["h"],
                            box["w"],
                            box["h"],
                            fill=0,
                            stroke=1,
                        )
                        for line in box["lines"]:
                            self.draw_tokens(
                                c,
                                line["tokens"],
                                self.left + line["x"],
                                top + line["y"],
                            )
                if "images" in l:
                    gap = 17
                    xx = (
                        W / 2
                        - (
                            sum(el[1] for el in l["images"])
                            + (len(l["images"]) - 1) * gap
                        )
                        / 2
                    )
                    align = self.bs[l["b"]].get("align")
                    if align == "left":
                        xx = self.left
                    elif align == "right":
                        xx = self.left + self.width - l["images"][0][1]
                    for name, fw, fh in l["images"]:
                        c.drawImage(
                            ImageReader(str(self.folder / name)),
                            xx,
                            H - h - fh / 2,
                            width=fw,
                            height=fh,
                            mask="auto",
                        )
                        xx += fw + gap
                elif "aside" in l:
                    name, fw, fh = l["aside"]
                    c.drawImage(
                        ImageReader(str(self.folder / name)),
                        self.left + 1,
                        H - h - (l["total"] - 1) * l["lead"] / 2 - fh / 2,
                        width=fw,
                        height=fh,
                        mask="auto",
                    )
                private = self.bs[l["b"]].get("private")
                if private:
                    if l["kind"] == "solution":
                        c.setFillColorRGB(0.035, 0.23, 0.34)
                    elif l["kind"] == "explanation":
                        c.setFillColorRGB(0.18, 0.235, 0.27)
                self.draw_tokens(c, l["tokens"], x, h)
                if private:
                    c.setFillGray(0)
            # Local provenance is deliberately outside the simulated text area.
            if idx == 0 or self.doc["mode"] != "student":
                c.setFont("song", 9)
                c.setFillGray(0.37)
                c.drawRightString(self.left + self.width, H - self.top + 25, badge)
                c.setFillGray(0)
            footer = (
                self.doc["subject"]
                + "试题第 "
                + str(idx + 1)
                + " 页（共 "
                + str(len(self.pages))
                + " 页）"
            )
            it = self.tokens(dict(kind="credit", text=footer, sec="social"))
            self.draw_tokens(c, it, W / 2 - sum(t["w"] for t in it) / 2, self.foot)
            c.showPage()
        c.save()
        if trace:
            flat = [
                {k: v for k, v in l.items() if k not in ("tokens", "cells")}
                for l in self.lines
            ]
            source_hash = hashlib.sha256(
                json.dumps(self.raw, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            assets = {
                name: hashlib.sha256((self.folder / name).read_bytes()).hexdigest()
                for b in self.bs
                for name in b.get("images", [])
                + ([b["aside"]] if b.get("aside") else [])
            }
            stats = dict(
                edition=self.doc["mode"],
                subject=self.doc["subject"],
                repair=self.trail,
                badge=badge,
                events=self.events,
                source_sha256=source_hash,
                assets=assets,
                pdf_sha256=hashlib.sha256(Path(file).read_bytes()).hexdigest(),
                pages=len(self.pages),
                source=self.doc.get("source"),
                questions=self.numbers,
                mode=self.mode,
                profile=self.cfg,
                lines=flat,
                warnings=self.warn,
                validation=self.validation,
                fallbacks={str(k): v for k, v in self.fallback.items()},
            )
            Path(file).with_suffix(".layout.json").write_text(
                json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf8"
            )
