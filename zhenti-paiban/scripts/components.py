"""Shared semantic inline components. All dimensions in PDF pt, y grows down in the event log."""

import json
import re
import unicodedata
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from fonts import fonts
from fontTools.ttLib import TTFont
from reportlab.lib.pagesizes import A4

H = A4[1]
SPEC = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf8"))
PROFILES = SPEC["profiles"]
TAGS = {q["key"] for q in SPEC["components"]} - {"blank"}
RE_TAG = re.compile("⟦(" + "|".join(sorted(TAGS)) + r")\|([^⟦⟧]*)⟧")
CIRCLE = "①②③④⑤⑥⑦⑧⑨⑩"
LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ甲乙丙丁戊己庚辛壬癸" + CIRCLE
STIFF = {"box", "slot", "blank"}


def gets_dot(g):
    return len(g) == 1 and unicodedata.category(g)[0] in ("L", "N")


def mark_word_slot(s):
    return re.sub("⟦u[|][\\s_]+([" + LABELS + "])[\\s_]+⟧", r"⟦slot|\1⟧", s)


def pieces(text):
    last = 0
    for m in RE_TAG.finditer(text):
        if m.start() > last:
            yield "", text[last : m.start()]
        if m[1] == "slot" and (len(m[2]) != 1 or m[2] not in LABELS):
            raise ValueError("填空标号须为单个大写拉丁字母、天干或圈码 ① 至 ⑩")
        if m[1] == "box" and not re.fullmatch("[A-Z]", m[2]):
            raise ValueError("断句框只接受单个大写拉丁字母")
        if m[1] == "dot" and not any(map(gets_dot, m[2])):
            raise ValueError("加点范围内无有效文字")
        if not m[2].strip():
            raise ValueError("标记内容为空")
        if "_" in m[2]:
            raise ValueError("标记内部不能叠加填空，带标号的横线请用 slot")
        yield m[1], m[2]
        last = m.end()
    if last < len(text):
        yield "", text[last:]


def token_shape(m, g, n, em, mode, f):
    p = PROFILES[mode]
    if m == "box":
        return "latin", em * p["frame_cell"], n * p["frame_letter"], "box"
    if m == "slot":
        f = "latin" if g.isascii() else "song"
        return f, em * p["slot_num" if g in CIRCLE else "slot_latin"], n, "slot"
    if g.startswith("_"):
        if not 4 <= len(g) <= 48:
            raise ValueError("填空使用连续 4 至 48 个半角下划线，超长空须另起作答行")
        return f, em * len(g) / 2, n, "blank"
    return None


@lru_cache(None)
def ink_bbox(c, f):
    path, index = fonts()[{"latin": "西文", "song": "华文宋体"}[f]]
    with TTFont(path, fontNumber=index, lazy=True) as font:
        name = font.getBestCmap().get(ord(c))
        if name is None:
            raise ValueError("标号缺字 " + c)
        b = font["glyf"][name]
        return tuple(
            v / font["head"].unitsPerEm for v in (b.xMin, b.yMin, b.xMax, b.yMax)
        )


def centered(c, ch, f, n, cx, cy):
    x0, y0, x1, y1 = ink_bbox(ch, f)
    c.setFont(f, n)
    c.drawString(cx - n * (x0 + x1) / 2, H - cy - n * (y0 + y1) / 2, ch)


def events(items, x, cy, n, mode):
    p = PROFILES[mode]
    result = []

    def put(k, left, center, w, h, pen, ch="", **more):
        result.append(
            dict(kind=k, x=left, y=center, w=w, h=h, pen=pen, char=ch, **more)
        )

    for key, group in groupby(items, key=lambda t: (t["m"], t.get("run"))):
        m = key[0]
        group = list(group)
        length = sum(t["w"] for t in group)
        sz = group[0]["n"] if group else n
        if m == "u":
            put(m, x, cy + p["u_y"] * sz, length, 0, p["u_pen"])
        if m == "wave":
            cycles = max(1, round(length / (p["wave_period"] * sz)))
            put(
                m,
                x,
                cy + p["wave_y"] * sz,
                length,
                2 * p["wave_amp"] * sz,
                p["wave_pen"],
                cycles=cycles,
            )
        for t in group:
            w = t["w"]
            g = t["t"]
            sz = t["n"]
            if m == "dot" and gets_dot(g):
                d = p["dot_d"] * sz
                put(m, x + (w - d) / 2, cy + p["dot_y"] * sz, d, d, 0, g)
            if m == "box":
                a = n * p["frame_w"]
                put(
                    m,
                    x + (w - a) / 2,
                    cy,
                    a,
                    n * p["frame_h"],
                    p["frame_pen"],
                    g,
                    font=t["f"],
                    size=sz,
                )
            if m == "slot" or m == "blank":
                put(
                    m,
                    x,
                    cy + p[m + "_y"] * sz,
                    w,
                    0,
                    p[m + "_pen"],
                    g if m == "slot" else "",
                    font=t["f"],
                    size=sz,
                )
            x += w
    return result


def paint(c, ev, draw_text=True):
    for e in ev:
        k, x, y, w, h, pen, g = (
            e[z] for z in ("kind", "x", "y", "w", "h", "pen", "char")
        )
        if pen:
            c.setLineWidth(pen)
        if k == "box":
            c.rect(x, H - y - h / 2, w, h, stroke=1, fill=0)
            if draw_text:
                centered(c, g, e["font"], e["size"], x + w / 2, y)
        elif k == "dot":
            c.circle(x + w / 2, H - y, h / 2, fill=1, stroke=0)
        elif k in ("u", "blank", "slot"):
            c.line(x, H - y, x + w, H - y)
            if draw_text and k == "slot":
                centered(c, g, e["font"], e["size"], x + w / 2, y - e["size"] * 0.49)
        elif k == "wave":
            path = c.beginPath()
            yy = H - y
            path.moveTo(x, yy)
            dx = w / (2 * e["cycles"])
            amp = h * 2 / 3
            for j in range(2 * e["cycles"]):
                a = x + dx * j
                d = amp if j % 2 == 0 else -amp
                path.curveTo(a + dx / 3, yy + d, a + dx * 2 / 3, yy + d, a + dx, yy)
            c.drawPath(path)
