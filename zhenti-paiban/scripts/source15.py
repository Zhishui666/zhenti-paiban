"""Read and validate the public interchange surface. No model, URL fetch or external asset path."""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from PIL import Image

KINDS = set(
    "school title meta section instruction parent material credit stem option sentence_bank image note table".split()
)
STATUS = {"missing", "source_provided", "reviewed"}
MARK = re.compile(
    r"\{\{visual:([^|{}\n]+)\|(underline|blank|emphasis-dot|wave|box|slot|superscript)\|([^{}\n]+)\}\}"
)
BANNED = re.compile(
    r"【(?:答案|参考答案|解析|详解|解答|试题分析|考查目标|导语|参考译文|\d+题详解)】|^(?:参考答案|答案[：:]|正确答案[：:]|故选[A-F]|解析[：:]|得分率|答题统计|本题考查学生)",
    re.M,
)
CN = "一二三四五六七八九十"


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fingerprint(d):
    return sha(
        json.dumps(
            d,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    )


def no_dupes(pairs):
    d = {}
    for k, v in pairs:
        need(k not in d, "重复的 JSON 字段 " + k[:40])
        d[k] = v
    return d


def decode(blob):
    need(len(blob) <= 64 * 1024 * 1024, "请将单份 DEX 控制在 64 MiB 以内")
    return json.loads(
        blob.decode("utf-8-sig"),
        object_pairs_hook=no_dupes,
        parse_constant=lambda _: need(False, "数字无效"),
    )


def read(path):
    return decode(Path(path).read_bytes())


def picture(a):
    data = a.get("data", "")
    mime, _, raw = data.partition(",")
    need(
        mime in ("data:image/png;base64", "data:image/jpeg;base64"),
        "只接收内嵌 PNG / JPEG",
    )
    buf = base64.b64decode(raw, validate=True)
    need(sha(buf) == a.get("sha256"), "题图与记录的摘要不一致")
    with Image.open(io.BytesIO(buf)) as im:
        need(
            im.format == ("PNG" if "png" in mime else "JPEG")
            and 256 <= im.width * im.height <= 32_000_000,
            "题图格式或尺寸异常",
        )
        im.load()
        need(im.convert("L").getextrema()[0] < 230, "题图近乎全白")
    return buf


def text_check(t, key, private=False):
    need(
        isinstance(t, str)
        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd⟦⟧]", t),
        key + " 有控制符、乱码或内部标记",
    )
    plain = MARK.sub(lambda m: m[3], t)
    need("{{visual:" not in plain and "}}" not in plain, key + " 有损坏的行内标记")
    if not private:
        need(
            not BANNED.search("\n".join(x.strip() for x in plain.splitlines())),
            key + " 的学生题面疑似混入答案或解析",
        )
    for m in MARK.finditer(t):
        if m[2] == "blank":
            need(
                bool(
                    re.fullmatch(
                        r"[ _　]+|[ _　]*[A-Z甲乙丙丁戊己庚辛壬癸①-⑩][ _　]*", m[3]
                    )
                ),
                key + " 填空标记不能包含答案",
            )
        else:
            need(m[3].strip(), key + " 空行内标记")


def number(x, where):
    need(
        x is None
        or (
            type(x) in (int, float)
            and x >= 0
            and x <= 10000
            and math.isfinite(x)
            and round(x, 4) == x
        ),
        where + " 分值须为空或非负有限数，至多四位小数",
    )
    return x


def cn(n):
    return (
        CN[n - 1]
        if 0 < n < 11
        else ("十" if n < 20 else CN[n // 10 - 1] + "十")
        + (CN[n % 10 - 1] if n % 10 else "")
    )


def prepare(raw):
    """Validate immutable source, then repair visible labels using unambiguous item metadata."""
    d = copy.deepcopy(raw)
    need(
        isinstance(d, dict)
        and d.get("schema") == "liumoxuan.dex.assembly"
        and d.get("format_version") in ("1.5", "1.5.0", "1.5.1", "1.5.2", "1.5.3"),
        "需要 DEX 1.5 整卷组装清单。旧版单题切片请先对源组装",
    )
    p = d["paper"]
    gs = d["groups"]
    it = d["items"]
    bs = d["flow"]
    assets = d.get("assets", {})
    need(
        isinstance(d["paper_id"], str)
        and d["paper_id"].strip()
        and len(d["paper_id"]) <= 200
        and p["title"].strip()
        and p["scope"] in ("paper", "excerpt"),
        "缺试卷编号、标题或范围",
    )
    need(
        p.get("semester") in (None, 1, 2) and not isinstance(p.get("semester"), bool),
        "学期无效",
    )
    need(
        isinstance(bs, list)
        and bs
        and 0 < len(it) <= 5000
        and gs
        and isinstance(assets, dict),
        "试卷为空或超过 5000 个作答项",
    )
    if d.get("source_sha256") is not None:
        need(
            re.fullmatch("[a-f0-9]{64}", d["source_sha256"]),
            "来源摘要须为 64 位小写十六进制字符",
        )
    text_check(p["title"], "试卷标题")
    text_check(p.get("subject") or "语文", "学科")
    number(p.get("total_score"), "整卷")
    for k, a in assets.items():
        picture(a)
        text_check(a.get("alt", ""), "图片描述")
    need(
        all(type(b.get("order")) is int for b in bs)
        and sorted(b["order"] for b in bs) == list(range(1, len(bs) + 1)),
        "内容块顺序必须从 1 连续且唯一",
    )
    bs.sort(key=lambda b: b["order"])
    ids = set()
    section = None
    prev = {}
    material = set()
    ordered = []
    seen = set()
    qs = []
    parts = set()
    stems = {}
    opts = defaultdict(list)
    edits = []
    lastq = None

    def change(b, field, after, rule, why):
        before = b.get(field, "")
        if before != after:
            edits.append(
                dict(
                    rule=rule,
                    block=b["id"],
                    field=field,
                    before=before,
                    after=after,
                    reason=why,
                )
            )
            b[field] = after

    for g, v in gs.items():
        need(
            v["questions"]
            and len(set(v["questions"])) == len(v["questions"])
            and len(set(v["materials"])) == len(v["materials"]),
            "题组题号或材料标识重复",
        )
        if v.get("teacher_notes"):
            text_check(v["teacher_notes"], g, True)
    for i, v in it.items():
        q = v["question"]
        part = v.get("part")
        g = v["group"]
        need(
            g in gs and type(q) is int and 1 <= q <= 9999 and q in gs[g]["questions"],
            f"{i} 母题归属无效",
        )
        need(
            part is None or re.fullmatch(r"[\w一-鿿①-⑳]{1,20}", str(part)),
            f"{i} 小题标识无效",
        )
        ident = (q, str(part) if part is not None else None)
        need(ident not in parts, "作答项题号重复 " + str(ident))
        parts.add(ident)
        for k in ("answer", "analysis"):
            v.setdefault(k, None)
            v.setdefault(k + "_status", "missing" if v[k] is None else None)
            status = v[k + "_status"]
            need(
                status in STATUS and (v[k] is None) == (status == "missing"),
                f"{i} 答案或解析与注明状态矛盾",
            )
            if v[k] is not None:
                text_check(v[k], i, True)
                need(v[k].strip(), f"{i} 存在空答案或解析")
        number(v.get("points"), i)
        need(
            v.get("answer_type") in (None, "reference", "sample", "model_essay"),
            "未识别的答案类型 " + i,
        )
        resp = v.get("response") or {}
        if "count" in resp:
            need(
                type(resp["count"]) is int and resp["count"] > 0,
                "答题区数量须为正整数 " + i,
            )
    private_images = set()
    for data in d.get("teacher_supplements", []):
        g = data["group"]
        need(g in gs and data["blocks"], "教师补充资料缺少归属或正文")
        for line in data["blocks"]:
            text_check(line["text"], g, True)
            need(line["text"].strip(), "教师补充段落为空")
        if data.get("asset") is not None:
            ref = data["asset"]
            need(ref in assets, "教师补图不存在")
            private_images.add(assets[ref]["sha256"])
            ratio = data.get("width_ratio_of_text", 0.74)
            need(type(ratio) in (int, float) and 0 < ratio <= 1, "教师补图宽度无效")
    for b in bs:
        k = b["kind"]
        key = b["id"]
        g = b.get("group")
        q = b.get("question")
        i = b.get("item")
        need(
            k in KINDS and isinstance(key, str) and key and key not in ids,
            "未知类型或重复内容块 " + str(key),
        )
        ids.add(key)
        t = b["text"]
        text_check(t, key)
        text_check(b.get("number", ""), key)
        need(t.strip() or k in ("image", "table"), "空内容块 " + key)
        if k == "section":
            section = key
        need(b.get("section") == section, "板块引用失效 " + key)
        need(
            b.get("page") is None or type(b["page"]) is int and b["page"] >= 1,
            "来源页码异常 " + key,
        )
        need(type(b.get("break_before", False)) is bool, "分页标志须为布尔值")
        need(g is None or g in gs, "题组不存在 " + key)
        if q is not None:
            need(g in gs and q in gs[g]["questions"], "母题引用失效 " + key)
        if k == "material" or "material" in b:
            need(
                g in gs and b["material"] in gs[g]["materials"],
                "共享材料引用失效 " + key,
            )
            if k in ("material", "image"):
                material.add((g, b["material"]))
        if i is not None or k in ("stem", "option", "sentence_bank"):
            need(
                i in it and it[i]["question"] == q and g == it[i]["group"],
                "作答项错绑 " + key,
            )
            if k == "stem":
                need(i not in seen, "作答题干重复 " + i)
                seen.add(i)
                ordered.append(i)
                stems[i] = b
                if q != lastq:
                    need(q not in qs, "同一母题下小题不连续 " + str(q))
                    qs.append(q)
                    lastq = q
                part = it[i].get("part")
                num = b.get("number", "")
                need(not num or len(num) <= 30, "编号字段过长，疑似包含正文 " + key)
                if part is None:
                    want = f"{q}. "
                    if not num and re.match(r"^\d+[.．、]\s*", t):
                        prefix = re.match(r"^\d+[.．、]\s*", t)[0]
                        change(
                            b, "text", t[len(prefix) :], "Q02", "题号移入独立编号字段"
                        )
                    if not re.fullmatch(rf"\s*{q}[.．、]\s*", num):
                        change(b, "number", want, "Q01", "采用作答项的原题号")
                else:
                    if not re.fullmatch(
                        rf"\s*[（(]?{re.escape(str(part))}[）).．、]?\s*", num
                    ):
                        change(b, "number", f"（{part}）", "Q03", "采用已绑定的小题号")
            else:
                need(ordered and ordered[-1] == i, "题图或附属块与题干不连续 " + key)
                if k == "option":
                    opts[i].append(b)
        if k == "parent" and q is not None:
            if re.match(r"^[0-9]+[.．、]", t):
                change(
                    b,
                    "text",
                    re.sub(r"^\d+(?=[.．、])", str(q), t),
                    "Q04",
                    "按所属母题校正题号",
                )
        if k == "table":
            rows = b["rows"]
            need(
                rows
                and rows[0]
                and len(rows[0]) <= 7
                and all(isinstance(r, list) and len(r) == len(rows[0]) for r in rows),
                "表格须为 1 至 7 列矩形数组",
            )
            for r in rows:
                for cell in r:
                    text_check(cell, key)
        if k == "image":
            a = b["anchor"]
            side = b.get("composition", "below")
            need(side in ("below", "left_of_stem"), "题图的排印位置无效")
            if side == "left_of_stem":
                need(
                    i
                    and prev.get("kind") == "stem"
                    and not b.get("break_before")
                    and b.get("page") == prev.get("page")
                    and 0 < a["width_ratio_of_text"] <= 0.45,
                    "左图须紧随同页题干，且不超过正文宽的 45%",
                )
            need(
                not t.strip() and not b.get("number"),
                "图片说明请另列为注记，不可静默漏排 " + key,
            )
            need(
                b["asset"] in assets
                and prev
                and a["after"] == prev["id"]
                and g == prev.get("group")
                and (not i or prev.get("item") == i),
                "题图锚点失效 " + key,
            )
            need(
                assets[b["asset"]]["sha256"] not in private_images,
                "教师补图与学生题图不可复用",
            )
            need(
                a["align"] in ("center", "left", "right")
                and a["placement"] == "below"
                and 0 < a["width_ratio_of_text"] <= 1,
                "题图对齐或宽度无效",
            )
        prev = b
    need(seen == set(it), "作答项和题干不一一对应")
    if p["scope"] == "paper":
        first = p.get("first_question", 1)
        need(
            type(first) is int and qs == list(range(first, first + len(qs))),
            "整卷母题号缺失或乱序，请核对原卷或节选范围",
        )
    for q in qs:
        rows = [v for v in it.values() if v["question"] == q]
        numbered = [str(it[i].get("part")) for i in ordered if it[i]["question"] == q]
        if len(numbered) > 1 and all(v.isdecimal() for v in numbered):
            start = 1 if p["scope"] == "paper" else int(numbered[0])
            need(
                [int(v) for v in numbered] == list(range(start, start + len(numbered))),
                f"第 {q} 题小题序号缺失或错序",
            )
        need(
            len({r["group"] for r in rows}) == 1
            and (len(rows) == 1 or all(r.get("part") is not None for r in rows)),
            "同一母题混用整题和小题或跨组重复",
        )
    for g, group in gs.items():
        need(
            set(group["questions"])
            == {v["question"] for v in it.values() if v["group"] == g},
            "题组题号与作答项不一致 " + g,
        )
        need(all((g, m) in material for m in group["materials"]), "题组缺材料 " + g)
    for i, v in it.items():
        need(
            all((v["group"], m) in material for m in v["material_refs"]),
            "作答项引用了缺失材料 " + i,
        )
        resp = v.get("response") or {}
        if (
            opts[i]
            or resp.get("kind") == "choice"
            or re.search("正确的一项|恰当的一项|符合文意的一项", stems[i]["text"])
        ):
            n = resp.get("count") if resp.get("kind") == "choice" else 4
            need(type(n) is int and 2 <= n <= 26, f"第 {i} 题候选数量无效")
            letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:n]
            select = resp.get("select")
            if select is not None:
                need(type(select) is int and 1 <= select <= n, f"第 {i} 题应选数无效")
            if (
                not opts[i]
                and resp.get("kind") == "choice"
                and "断句" in stems[i]["text"]
            ):
                bank = [
                    MARK.sub(lambda m: m[3], z["text"])
                    for z in bs
                    if z["kind"] == "sentence_bank" and z.get("item") == i
                ]
                need(
                    len(bank) == 1 and "".join(re.findall("[A-Z]", bank[0])) == letters,
                    f"第 {i} 题断句标号缺失、错序或数量不符",
                )
            else:
                need(
                    len(opts[i]) == n,
                    f"第 {i} 题应有 {n} 个选项，实有 {len(opts[i])} 个",
                )
            for j, row in enumerate(opts[i]):
                t = row.get("number", "") + row["text"]
                need(
                    re.match(r"^\s*" + letters[j] + r"[.．、)）:：\s]", t),
                    f"第 {i} 题选项错序或标签失效",
                )
            if v["answer"] and re.fullmatch(r"[A-Z]+", v["answer"].strip()):
                ans = v["answer"].strip()
                need(
                    len(set(ans)) == len(ans)
                    and (select is None or select == len(ans)),
                    f"第 {i} 题答案重复或与应选数不符",
                )
                need(
                    set(ans) <= set(letters),
                    f"第 {i} 题答案超出选项范围",
                )

    # Repair a unique heading discrepancy only when its neighbours establish a sequence.
    def headings(rows, pat, field, alphabet=None):
        ms = [re.match(pat, b["text"]) for b in rows]
        if len(rows) < 2 or not all(ms) or len(rows) > 50:
            return
        expected = [cn(n + 1) if not alphabet else alphabet[n] for n in range(len(ms))]
        dif = [j for j, m in enumerate(ms) if m[1] != expected[j]]
        if len(dif) == 1:
            j = dif[0]
            m = ms[j]
            s = rows[j]["text"]
            change(
                rows[j],
                "text",
                s[: m.start(1)] + expected[j] + s[m.end(1) :],
                field,
                "同层编号唯一异常，按相邻顺序校正",
            )
        elif dif:
            need(len(set(m[1] for m in ms)) == len(rows), "标题编号重复，依据不足")

    if p["scope"] == "paper":
        headings(
            [b for b in bs if b["kind"] == "section"],
            r"^([一二三四五六七八九十]+)、",
            "H01",
        )
        for s in [b["id"] for b in bs if b["kind"] == "section"]:
            headings(
                [
                    b
                    for b in bs
                    if b["kind"] == "instruction"
                    and b.get("section") == s
                    and re.match(r"^[（(][一二三四五六七八九十]+[）)]", b["text"])
                ],
                r"^[（(]([一二三四五六七八九十]+)[）)]",
                "H02",
            )
        for g, r in gs.items():
            rows = [
                b
                for b in bs
                if b.get("group") == g
                and b["kind"] in ("instruction", "material")
                and re.fullmatch(r"材料[一二三四五六七八九十]+[：:]?", b["text"])
            ]
            if len(rows) == len(r["materials"]):
                headings(rows, r"^材料([一二三四五六七八九十]+)", "L01")
        for b in bs:
            if b["kind"] != "instruction" or not b.get("group"):
                continue
            qq = [q for q in qs if q in gs[b["group"]]["questions"]]
            if not qq or qq != list(range(qq[0], qq[-1] + 1)) or len(qq) < 2:
                continue
            m = re.search(
                r"完成(?:第)?\s*(\d+)\s*([—–－~～至-])\s*(\d+)\s*题", b["text"]
            )
            if m and [int(m[1]), int(m[3])] != [qq[0], qq[-1]]:
                change(
                    b,
                    "text",
                    b["text"][: m.start(1)]
                    + str(qq[0])
                    + m[2]
                    + str(qq[-1])
                    + b["text"][m.end(3) :],
                    "G01",
                    "依实际题组校正导语范围",
                )
    return d, ordered, qs, edits
