"""Evidence-backed nullable scores. Count each leaf once and compare independent levels."""

import re
from collections import defaultdict
from decimal import Decimal

from source15 import MARK, fingerprint, need, number, prepare

FLOAT = r"([0-9]+(?:\.[0-9]{1,4})?)"
BLOCK = r"[（(]\s*" + FLOAT + r"\s*分\s*[）)]"


def value(n):
    if n is None:
        return None
    v = Decimal(str(n))
    return int(v) if v == v.to_integral_value() else float(v)


def total(xs):
    nums = [Decimal(str(x)) for x in xs if x is not None]
    return value(sum(nums)) if nums else None


def same(where, *vals):
    v = {Decimal(str(x)) for x in vals if x is not None}
    need(len(v) <= 1, where + " 的分值冲突 " + " / ".join(str(x) for x in sorted(v)))
    return value(next(iter(v))) if v else None


def labels(t):
    t = t.strip()
    m = re.search(r"[（(]([^()（）]*)[）)]\s*[。．.]?$", t)
    if not m:
        return None, None, None, None
    s = m[1]

    def find(pat):
        v = re.findall(pat, s)
        need(len(v) <= 1, "标题中有重复分值 " + t[:24])
        return value(v[0]) if v else None

    per = find(r"每(?:题|小题)\s*" + FLOAT + r"\s*分")
    space = find(r"每空\s*" + FLOAT + r"\s*分")
    headings = re.sub(r"每(?:题|小题|空)\s*" + FLOAT + r"\s*分", "", s)
    tokens = re.findall(
        r"(?:^|[,，、;；\s]|共|计|总分|满分|题)\s*"
        + FLOAT
        + r"\s*分(?:$|[,，、;；\s])",
        headings,
    )
    need(
        len(tokens) <= 1 and not re.search(r"[-－+]\d+\s*分", s),
        "无效或重复标题分值 " + t[:25],
    )
    score = value(tokens[0]) if tokens else None
    m = re.search(r"(?:共|含)\s*(\d+)\s*(?:小题|题)", s)
    return score, per, space, int(m[1]) if m else None


def visible(t):
    a = re.findall(BLOCK, t)
    need(
        len(a) <= 1 and not re.search(r"[（(]\s*[+－-][\d.]+\s*分\s*[）)]", t),
        "重复或异常的小题分值",
    )
    if not a:
        return None
    need(
        re.search(BLOCK + r"\s*(?:[（(]\s*[)）])?\s*[.。]?$", t)
        or re.match(r"^(?:\d+[.．、]|[（(]\d+[）)])?\s*" + BLOCK, t),
        "无法确认题干中的分值归属",
    )
    return value(a[0])


def aggregate(where, declared, children):
    # A parent value is a boundary, never another term of the sum.
    low = total(c["known"] for c in children)
    complete = bool(children) and all(c["score"] is not None for c in children)
    computed = total(c["score"] for c in children) if complete else None
    need(
        declared is None or low is None or low <= declared,
        where + f" 已知下级分值合计 {low} 超出 {declared}",
    )
    effective = same(where, declared, computed)
    return dict(
        declared=declared,
        computed=computed,
        score=effective,
        known=effective if effective is not None else low,
    )


def assess(raw):
    d, order, qs, edits = prepare(raw)
    p = d["paper"]
    it = d["items"]
    bs = d["flow"]
    sec = {}
    gs = {}
    parents = {}
    stems = {}
    meta = []
    locations = {}
    qkeys = defaultdict(list)
    for b in bs:
        k = b["kind"]
        s = b.get("section") or ""
        g = b.get("group")
        q = b.get("question")
        t = b["text"]
        if k == "meta" and p["scope"] == "paper":
            meta.extend(
                value(x)
                for x in re.findall(r"(?:满分|总分)\s*[：:]?\s*" + FLOAT + r"\s*分", t)
            )
        if k == "section":
            sec[b["id"]] = b
        elif (
            k == "instruction"
            and g
            and not b.get("item")
            and any(x is not None for x in labels(t))
        ):
            need(g not in gs, "同一题组出现重复计分标题")
            gs[g] = b
        elif k == "parent" and q is not None:
            need(q not in parents, "同一母题存在多个公共题干")
            parents[q] = b
        elif k == "stem":
            i = b["item"]
            stems[i] = b
            qkeys[q].append(i)
            locations[i] = s
    bysec = defaultdict(list)
    byg = defaultdict(list)
    for q, items in qkeys.items():
        need(len({locations[i] for i in items}) == 1, "母题跨越多个计分板块")
        bysec[locations[items[0]]].append(q)
        byg[it[items[0]]["group"]].append(q)
    for g, qq in byg.items():
        need(len({locations[qkeys[q][0]] for q in qq}) == 1, "同一题组跨计分板块")

    def read_amount(b, qq):
        if not b:
            return (None, None, None)
        score, unit, blank, count = labels(b["text"])
        if count is not None and count != len(qq):
            need(
                p["scope"] == "paper", "节选题数和原题组不同，请标明节选题号及分值范围"
            )
            old = b["text"]
            new = re.sub(
                r"((?:共|含)\s*)\d+(\s*(?:小题|题))",
                lambda m: m[1] + str(len(qq)) + m[2],
                old,
                count=1,
            )
            edits.append(
                dict(
                    rule="N01",
                    block=b["id"],
                    field="text",
                    before=old,
                    after=new,
                    reason="按原项归属核对题数",
                )
            )
            b["text"] = new
        return score, unit, blank

    sec_amt = {s: read_amount(sec.get(s), qq) for s, qq in bysec.items()}
    grp_amt = {g: read_amount(gs.get(g), qq) for g, qq in byg.items()}
    qscore = d.get("question_scores", {})
    need(
        isinstance(qscore, dict) and set(qscore) <= {str(q) for q in qs},
        "母题分值表有未知题号",
    )
    for name, n in qscore.items():
        number(n, "母题 " + name)
    done = set()
    for row in d.get("section_scores", []):
        s = row["section"]
        need(s in sec_amt and s in sec and s not in done, "板块分值表引用无效或重复")
        done.add(s)
        score, unit, blank = sec_amt[s]
        score = same("板块 " + s, score, number(row["score"], "板块 " + s))
        sec_amt[s] = (score, unit, blank)
    entry = {}
    qrows = {}
    grows = {}
    srows = {}
    for q, keys in qkeys.items():
        s = locations[keys[0]]
        g = it[keys[0]]["group"]
        st, each, blank = sec_amt[s]
        gt, ge, gb = grp_amt[g]
        parent = parents.get(q)
        pt, pe, pb = read_amount(parent, keys)
        declared = same(f"第 {q} 题", pt, each, ge, qscore.get(str(q)))
        if len(bysec[s]) == 1 and p["scope"] == "paper":
            declared = same(f"第 {q} 题", declared, st)
        if len(byg[g]) == 1 and p["scope"] == "paper":
            declared = same(f"第 {q} 题", declared, gt)
        for i in keys:
            b = stems[i]
            v = it[i]
            what = (
                "第 "
                + str(q)
                + (f"（{v['part']}）" if v.get("part") is not None else "")
                + " 题"
            )
            printed = visible(b.get("number", "") + b["text"])
            info = {
                "item": v.get("points"),
                "text": printed,
                "parent": declared if len(keys) == 1 else None,
                "per_item": pe,
            }
            space = same(what + "每空", blank, gb, pb)
            if space is not None:
                resp = v.get("response") or {}
                count = sum(
                    m[2] in ("blank", "slot") for m in MARK.finditer(b["text"])
                ) + len(re.findall(r"_{2,}", MARK.sub("", b["text"])))
                if count and resp.get("kind") == "blank":
                    need(count == resp["count"], what + " 填空数量和答题区不同")
                if count:
                    info["per_blank"] = value(Decimal(str(space)) * count)
            val = same(what, *info.values())
            number(val, what)
            src = next((name for name, num in info.items() if num is not None), None)
            entry[i] = dict(
                item=i,
                question=q,
                part=v.get("part"),
                group=g,
                section=s,
                points=val,
                source=src,
                raw=v.get("points"),
                displayed=printed,
                answer=v["answer_status"],
                analysis=v["analysis_status"],
            )
            if val is not None and v.get("points") is None:
                edits.append(
                    dict(
                        rule="S02",
                        block=b["id"],
                        field="points",
                        before=None,
                        after=val,
                        reason="原题有明确分值依据 " + src,
                    )
                )
        qrows[q] = dict(
            question=q,
            group=g,
            section=s,
            **aggregate(
                "第 " + str(q) + " 题",
                declared,
                [
                    dict(known=entry[i]["points"], score=entry[i]["points"])
                    for i in keys
                ],
            ),
        )
    for g, qq in byg.items():
        grows[g] = dict(
            group=g,
            section=qrows[qq[0]]["section"],
            **aggregate("题组 " + g, grp_amt[g][0], [qrows[q] for q in qq]),
        )
    for s, qq in bysec.items():
        srows[s] = dict(
            section=s,
            title=sec[s]["text"] if s else "未分板块",
            **aggregate(
                sec[s]["text"] if s else "未分板块",
                sec_amt[s][0],
                [r for r in grows.values() if r["section"] == s],
            ),
        )
    need(
        not set(sec).difference(srows)
        or not any(
            labels(sec[s]["text"])[0] is not None for s in set(sec).difference(srows)
        ),
        "有分值的板块缺少作答项",
    )
    full = p["scope"] == "paper"
    declared = same("试卷满分", p.get("total_score"), *meta) if full else None
    combined = aggregate("整卷" if full else "节选", declared, list(srows.values()))
    sums = [r["points"] for r in entry.values()]
    recorded = sum(v is not None for v in sums)
    known_sum = total(sums)
    report = dict(
        source=fingerprint(raw),
        paper_id=d["paper_id"],
        scope=p["scope"],
        title=p["title"],
        questions=len(qs),
        items=len(order),
        declared_total=declared,
        total=combined["score"] if full else None,
        computed=combined["computed"],
        known_sum=known_sum,
        question_sum=total(x["score"] for x in qrows.values()),
        question_unknown=sum(x["score"] is None for x in qrows.values()),
        known_count=recorded,
        unknown_count=len(sums) - recorded,
        answers=sum(bool(v.get("answer")) for v in it.values()),
        analyses=sum(bool(v.get("analysis")) for v in it.values()),
        state=(
            "verified"
            if recorded == len(sums) and combined["score"] is not None
            else "partial"
            if recorded
            else "unspecified"
        ),
        sections=list(srows.values()),
        groups=list(grows.values()),
        parents=list(qrows.values()),
        entries=list(entry.values()),
        edits=edits,
    )
    return d, report
