"""The only place where a classroom view is projected from a teacher-bearing DEX."""

import re
from collections import Counter
from pathlib import Path

from components import gets_dot, pieces
from source15 import BANNED, MARK, need, picture, sha

MODES = {"student": "学生版", "end": "教师版 · 卷末答案", "inline": "教师版 · 题后答案"}


def inline(t):
    def map_mark(m):
        k = m[2]
        v = m[3]
        if k == "blank":
            label = v.strip(" _　")
            if label:
                return "⟦slot|" + label + "⟧"
            return "_" * max(4, len(v.replace("　", "__")))
        name = {
            "underline": "u",
            "wave": "wave",
            "emphasis-dot": "dot",
            "slot": "slot",
            "box": "box",
            "superscript": "sup",
        }[k]
        return "⟦" + name + "|" + v + "⟧"

    s = MARK.sub(
        map_mark, t.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    )
    return re.sub(
        "_{1,3}(?!_)",
        lambda m: "____" if m.start() == 0 or s[m.start() - 1] != "_" else m[0],
        s,
    )


def plain(t):
    return re.sub(r"⟦\w+\|([^⟧]*)⟧", r"\1", t)


def label(v):
    n = str(v["question"])
    if v.get("part") is not None:
        p = str(v["part"])
        n += p if re.fullmatch("[①-⑳]", p) else f"（{p}）"
    return n


def classify(t, default="social"):
    for pat, sec in [
        ("诗歌|古诗|诗词|这首词|古代诗", "poem"),
        ("文言|古代散文|古文|节选文字", "classical"),
        ("积累|应用|运用|语言|基础", "lang"),
        ("默写|名篇名句", "fill"),
        ("写作|作文", "essay"),
        ("文学类|小说|散文|现代文阅读[Ⅱ二]", "lit"),
        ("论述|信息|阅读", "social"),
    ]:
        if re.search(pat, t):
            return sec
    return default


def sections(d):
    result = {}
    section = "social"
    current = section
    for b in d["flow"]:
        k = b["kind"]
        t = b["text"]
        if k == "section":
            section = current = classify(t)
        if k == "instruction" and not b.get("item") and not t.startswith("材料"):
            current = classify(t, section)
        if k == "material" and b.get("role") == "title" and current == "social":
            current = "lit"
        result[b["id"]] = current
    return result


def stats(bs):
    marks = Counter()
    figs = 0
    for b in bs:
        t = b["text"]
        figs += len(b.get("images", [])) + int(bool(b.get("aside")))
        for style, s in pieces(t):
            need("⟦" not in s and "⟧" not in s, "未知的行内标记")
            if style:
                marks[style] += 1
            if style == "dot":
                marks["points"] += sum(map(gets_dot, s))
            marks["blank"] += len(re.findall("_{2,}", s))
    return dict(marks=dict(marks), figures=figs)


def answer_tag(v):
    return {"model_essay": "范文", "sample": "示例"}.get(v.get("answer_type"), "答案")


def to_view(d, report, mode, folder):
    need(mode in MODES, "未知版本")
    if mode != "student":
        missing = [label(v) for v in d["items"].values() if not v.get("answer")]
        need(
            not missing,
            "教师版不能发布，原卷未提供以下题目的答案 "
            + "、".join(missing[:12])
            + (" 等" if len(missing) > 12 else ""),
        )
    entries = {x["item"]: x for x in report["entries"]}
    its = d["items"]
    bs = d["flow"]
    sec = sections(d)
    blocks = []
    aids = {}
    group_last = {}
    seq = []
    last = {}
    keygroup = {}
    first = {}
    page = None
    stem_label = {}
    for ix, b in enumerate(bs):
        k = b["kind"]
        i = b.get("item")
        if k == "stem":
            first[i] = ix
            seq.append(i)
            keygroup[i] = "item-" + str(len(seq))
            group_last[b["group"]] = i
            stem_label[i] = b["text"]
        if i:
            last[i] = ix
        elif (
            k in ("image", "table", "note", "credit")
            and seq
            and (
                b.get("question") == its[seq[-1]]["question"]
                or (k == "image" and bs[ix - 1].get("item") == seq[-1])
            )
        ):
            last[seq[-1]] = ix

    def store_image(ref):
        buf = picture(d["assets"][ref])
        img = sha(buf) + (".jpg" if buf[:2] == b"\xff\xd8" else ".png")
        target = Path(folder) / img
        if not target.exists():
            target.write_bytes(buf)
        need(not target.is_symlink() and target.read_bytes() == buf, "工作区题图冲突")
        return img

    def solution(i):
        v = its[i]
        n = label(v)
        group = v["group"]
        pos = len(blocks)

        def emit(k, s, **kw):
            blocks.append(
                dict(
                    kind=k,
                    text=s,
                    sec="social",
                    source=-1,
                    private=True,
                    answer_for=i,
                    group=None,
                    **kw,
                )
            )

        for j, text in enumerate(
            [x.strip() for x in inline(v["answer"]).splitlines() if x.strip()]
        ):
            if not j:
                emit("solution", f"{n}　{answer_tag(v)}　" + text)
            elif (
                j == 1
                and v.get("response", {}).get("kind") == "essay"
                and len(text) < 25
            ):
                emit("example_title", text)
            else:
                emit("answer_body", text)
        if v.get("analysis"):
            for j, t in enumerate(
                [x.strip() for x in inline(v["analysis"]).splitlines() if x.strip()]
            ):
                emit("explanation", ("解析　" if j == 0 else "") + t)
        note = d["groups"][group].get("teacher_notes")
        if note and group_last[group] == i:
            for j, t in enumerate(
                [x.strip() for x in inline(note).splitlines() if x.strip()]
            ):
                emit("explanation", ("本组补充　" if j == 0 else "") + t)
        if group_last[group] == i:
            for record in d.get("teacher_supplements", []):
                if record["group"] != group:
                    continue
                for line in record["blocks"]:
                    for frag in inline(line["text"]).splitlines():
                        if frag.strip():
                            emit("explanation", frag.strip())
                if record.get("asset") is not None:
                    emit(
                        "fig",
                        "",
                        images=[store_image(record["asset"])],
                        align="center",
                        ratio=record.get("width_ratio_of_text", 0.74),
                    )
        # The answer and its first line of explanation travel together when short.
        if len(blocks) > pos + 1 and len(blocks[pos]["text"]) < 40:
            blocks[pos]["pair"] = True
        aids[i] = [pos, len(blocks) - 1]

    # Take all intervening material with a stem, including untagged quotations
    # in writing prompts. Its answer must follow the last attached requirement.
    spans = {}
    for item in seq:
        for index in range(first[item], last[item] + 1):
            need(
                index not in spans and bs[index]["kind"] != "section",
                "题干及附件跨题或跨板块",
            )
            spans[index] = item
    end_at = {j: i for i, j in last.items()}
    need(len(end_at) == len(seq), "两个作答项争用同一答案插入点")
    for ix, b in enumerate(bs):
        k = b["kind"]
        i = b.get("item")
        g = b.get("group")
        s = sec[b["id"]]
        t = inline(b.get("number", "") + b["text"])
        pg = b.get("page")
        force = bool(
            ix
            and (
                b.get("break_before")
                or (pg is not None and page is not None and pg != page)
            )
        )
        if pg is not None:
            page = pg
        if i is None and ix in spans:
            i = spans[ix]
        group = keygroup.get(i)
        start = len(blocks)

        def add(kind, txt, **kw):
            nonlocal force
            blocks.append(
                dict(
                    kind=kind,
                    text=txt,
                    sec=s,
                    source=ix,
                    source_id=b["id"],
                    source_page=pg,
                    force=force,
                    group=group,
                    item=i,
                    private=False,
                    **kw,
                )
            )
            force = False

        if k == "image":
            a = d["assets"][b["asset"]]
            img = store_image(b["asset"])
            ratio = b["anchor"]["width_ratio_of_text"]
            if b.get("composition") == "left_of_stem":
                need(
                    blocks
                    and blocks[-1].get("item") == i
                    and blocks[-1]["source"] == ix - 1
                    and blocks[-1]["kind"] in ("q", "subq"),
                    "左图须与一段完整题干相邻",
                )
                blocks[-1].update(aside=img, aside_ratio=ratio, image_source=ix)
            else:
                add(
                    "fig",
                    "",
                    images=[img],
                    align=b["anchor"]["align"],
                    ratio=ratio,
                    alt=a.get("alt", ""),
                )
        elif k == "table":
            if t.strip():
                add("guide", t)
            rows = [[inline(c) for c in r] for r in b["rows"]]
            need(
                all("\n" not in c for r in rows for c in r), "表格内硬换行需要拆成多行"
            )
            add(
                "table",
                "".join(map("".join, rows)),
                grid=rows,
                weights=[1] * len(rows[0]),
            )
        else:
            kind = {
                "school": "source",
                "title": "subject",
                "meta": "detail",
                "section": "major",
                "instruction": "guide",
                "parent": "q",
                "stem": "q",
                "option": "opt",
                "credit": "credit",
                "material": "body",
                "sentence_bank": "extra",
                "note": "note",
            }[k]
            if k == "parent" and not b.get("question"):
                kind = "guide"
            if k == "instruction":
                if re.match("^[（(][一二三四五六七八九十]+[）)]", t):
                    kind = "sub"
                elif re.fullmatch("材料[一二三四五六七八九十]+[：:]?", t):
                    kind = "label"
                elif b.get("item") or t.startswith("要求"):
                    kind = "instruction"
            if k == "stem":
                ent = entries[i]
                if its[i].get("part") is not None:
                    kind = "subq"
                if (
                    ent["points"] is not None
                    and ent["displayed"] is None
                    and kind == "q"
                ):
                    t += f"（{ent['points']}分）"
            if k == "sentence_bank" and (
                re.search("断句|字母", stem_label[i])
                and re.search(r"[一-鿿][A-Z][一-鿿]", t)
                and not "⟦" in t
            ):
                cand = "".join(re.findall("[A-Z]", t))
                if len(cand) > 1 and "断句" in stem_label[i]:
                    need(
                        cand == "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[: len(cand)],
                        "断句字母不连续",
                    )
                    t = re.sub("[A-Z]", lambda m: "⟦box|" + m[0] + "⟧", t)
            if "⟦box|" in t:
                kind = "breaks"
                letters = "".join(re.findall("⟦box[|]([A-Z])⟧", t))
                need(
                    letters and letters == "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[: len(letters)],
                    "断句候选标号不连续",
                )
                lines = [
                    x[3]
                    for a in bs[:ix]
                    if a.get("group") == g
                    for x in MARK.finditer(a["text"])
                    if x[2] in ("wave", "underline")
                ]
                strip = lambda z: re.sub("[^一-鿿0-9]", "", z)
                if lines:
                    need(
                        any(strip(t) == strip(z) for z in lines),
                        "断句文字与材料标线不一致",
                    )
                if (
                    i
                    and its[i].get("answer")
                    and re.fullmatch("[A-Z]+", its[i]["answer"])
                ):
                    need(set(its[i]["answer"]) <= set(letters), "断句答案超出候选范围")
            paragraphs = [x.strip() for x in t.splitlines() if x.strip()]
            for j, part in enumerate(paragraphs):
                role = kind
                if k == "material":
                    if b.get("role") in ("title", "author", "verse", "label", "extra"):
                        role = b["role"]
                    elif (
                        j == 0
                        and len(paragraphs) > 1
                        and len(part) <= 18
                        and not re.search("[，。、：！？；]", part)
                    ):
                        role = "title"
                    elif j == 1 and re.match(
                        "^[【〔（].{1,6}[】〕）][一-鿿]{2,6}$", part
                    ):
                        role = "author"
                    elif s == "poem" and len(part) <= 34:
                        role = "verse"
                    if s == "poem" and "⟦" not in part:
                        part = re.sub("([①-⑩])", r"⟦sup|\1⟧", part)
                elif j and kind in ("q", "opt", "subq"):
                    role = "extra"
                add(role, part)
        need(
            len(blocks) > start or (blocks and blocks[-1].get("image_source") == ix),
            "空展示块 " + b["id"],
        )
        if mode == "inline" and ix in end_at:
            solution(end_at[ix])
    if mode == "end":
        blocks.append(
            dict(
                kind="answer_title",
                text="参考答案与解析",
                sec="social",
                source=-1,
                private=True,
                force=True,
                group=None,
            )
        )
        for i in seq:
            solution(i)
    need(list(aids) == ([] if mode == "student" else seq), "答案顺序与作答项不一致")
    for j, b in enumerate(blocks):
        if b["kind"] == "q" and not b.get("item") and j + 1 < len(blocks):
            b["pair"] = True
        if b["kind"] == "solution" and mode == "inline" and j:
            blocks[j - 1]["after_question"] = True
        if not b.get("private"):
            need(not BANNED.search(plain(b["text"])), "教师标记混入学生卷")
    return dict(
        title=d["paper"]["title"],
        subject=d["paper"].get("subject") or "语文",
        mode=mode,
        tag=MODES[mode],
        numbers=list(dict.fromkeys(x["question"] for x in report["entries"])),
        blocks=blocks,
        validation=stats(blocks),
        source=report["source"],
        answer_spans=aids,
        edits=report["edits"],
    )
