"""Offline integration and error-path tests on self-authored or generated data."""

import base64
import copy
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from docx import Document
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1] / "zhenti-paiban"
sys.path.insert(0, str(root / "scripts"))
from checks import check_mapping
from flow15 import MODES, to_view
from ledger import assess
from paiban import publish, render, verify, write_new
from source15 import decode, read, sha


def fixture():
    return read(root / "assets/mini.dex.json")


def one(d, k):
    return next(b for b in d["flow"] if b["kind"] == k)


def refresh(d):
    for n, b in enumerate(d["flow"], 1):
        b["order"] = n
    return d


def remove_scores(d):
    d["paper"]["total_score"] = None
    for b in d["flow"]:
        b["text"] = re.sub(r"（(?:共)?\d+分）|满分 \d+ 分", "", b["text"])
    for v in d["items"].values():
        v["points"] = None
    return d


def enriched(d):
    im = Image.new("RGB", (320, 80), "white")
    draw = ImageDraw.Draw(im)
    for i in range(5):
        draw.rectangle((5 + 62 * i, 10 + 6 * i, 49 + 62 * i, 70), fill="#173c39")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    raw = buf.getvalue()
    d["assets"]["demo"] = {
        "alt": "示意图",
        "data": "data:image/png;base64," + base64.b64encode(raw).decode(),
        "sha256": sha(raw),
    }
    before = one(d, "material")
    ix = d["flow"].index(before)
    d["flow"].insert(
        ix + 1,
        dict(
            id="asset_a",
            kind="image",
            text="",
            asset="demo",
            page=None,
            section=before["section"],
            group="g1",
            material="river",
            anchor={
                "after": before["id"],
                "align": "center",
                "placement": "below",
                "width_ratio_of_text": 0.43,
            },
        ),
    )
    d["flow"].insert(
        ix + 2,
        dict(
            id="table_b",
            kind="table",
            text="",
            page=None,
            section=before["section"],
            group="g1",
            rows=[
                ["日期", "时间"],
                ["周一", "早晨"],
                ["周三", "{{visual:slot1|slot|A}}"],
            ],
        ),
    )
    return refresh(d)


class Contract(unittest.TestCase):
    def setUp(self):
        self.d = fixture()

    def test_source(self):
        self.assertEqual(
            self.d["source_sha256"], sha((root / "assets/mini-source.txt").read_bytes())
        )

    def test_order(self):
        self.d["flow"].reverse()
        d, r = assess(self.d)
        self.assertEqual(d["flow"][0]["order"], 1)
        self.assertEqual(self.d["flow"][-1]["order"], 1)
        self.assertEqual(
            (r["total"], r["known_sum"], r["questions"], r["items"]), (20, 20, 5, 6)
        )

    def test_duplicate_key(self):
        with self.assertRaises(ValueError):
            decode(b'{"items":1,"items":2}')

    def test_nan(self):
        with self.assertRaises(ValueError):
            decode(b'{"x":NaN}')

    def test_unscored(self):
        _, s = assess(remove_scores(self.d))
        self.assertIsNone(s["total"])
        self.assertIsNone(s["known_sum"])
        self.assertEqual(s["unknown_count"], 6)

    def test_partial(self):
        self.d["items"]["answer-unit-3"]["points"] = None
        _, s = assess(self.d)
        self.assertEqual((s["total"], s["known_sum"], s["unknown_count"]), (20, 18, 1))

    def test_only_explicit_essay(self):
        d = remove_scores(self.d)
        d["flow"][-1]["text"] += "（40分）"
        _, r = assess(d)
        self.assertEqual(r["known_sum"], 40)
        self.assertIsNone(r["total"])
        self.assertEqual(r["unknown_count"], 5)

    def test_bound_essay(self):
        d = remove_scores(self.d)
        d["flow"].insert(
            -1,
            dict(
                id="ess",
                kind="section",
                text="三、写作（60分）",
                page=None,
                section="ess",
            ),
        )
        d["flow"][-1]["section"] = "ess"
        _, r = assess(refresh(d))
        self.assertEqual(r["entries"][-1]["points"], 60)
        self.assertIsNone(r["total"])

    def test_zero_is_distinct(self):
        d = remove_scores(self.d)
        d["items"]["answer-unit-1"]["points"] = 0
        _, s = assess(d)
        self.assertEqual((s["known_sum"], s["unknown_count"]), (0, 5))

    def test_fraction(self):
        d = remove_scores(self.d)
        for v, n in zip(d["items"].values(), [0.1, 0.2, 0, 0, 0, 0]):
            v["points"] = n
        d["paper"]["total_score"] = 0.3
        self.assertEqual(assess(d)[1]["known_sum"], 0.3)

    def test_subtotal_above_total(self):
        self.d["items"]["answer-unit-6"]["points"] = None
        self.d["paper"]["total_score"] = 19
        one(self.d, "meta")["text"] = "试卷"
        with self.assertRaises(ValueError):
            assess(self.d)

    def test_excerpt(self):
        self.d["paper"].update(scope="excerpt", total_score=99)
        self.assertIsNone(assess(self.d)[1]["total"])

    def test_safe_repair(self):
        a = one(self.d, "stem")
        a["number"] = "99. "
        b = self.d["flow"][2]
        b["text"] = b["text"].replace("一、", "二、")
        c = one(self.d, "instruction")
        c["text"] = c["text"].replace("1—3", "1—5")
        snapshot = copy.deepcopy(self.d)
        fixed, report = assess(self.d)
        self.assertEqual(snapshot, self.d)
        self.assertEqual(one(fixed, "stem")["number"], "1. ")
        self.assertEqual(set(x["rule"] for x in report["edits"]), {"Q01", "H01", "G01"})
        self.assertFalse(assess(fixed)[1]["edits"])

    def test_untrusted_answers(self):
        d, r = assess(self.d)
        with tempfile.TemporaryDirectory() as td:
            v = to_view(d, r, "inline", td)
            solutions = [b for b in v["blocks"] if b["kind"] == "solution"]
            solutions[1]["text"] = solutions[0]["text"]
            with self.assertRaises(ValueError):
                check_mapping(d, v)

    def test_missing_teacher(self):
        self.d["items"]["answer-unit-1"].update(answer=None, answer_status="missing")
        with tempfile.TemporaryDirectory() as td:
            d, r = assess(self.d)
            check_mapping(d, to_view(d, r, "student", td))
            for mode in ("inline", "end"):
                with self.assertRaises(ValueError):
                    to_view(d, r, mode, td)

    def test_bad_mark(self):
        one(self.d, "material")["text"] = "{{visual:q|incorrect|不应原样显示}}"
        with self.assertRaises(ValueError):
            assess(self.d)

    def test_invalid_numbers(self):
        for x in (False, True, -1, 0.11111, float("nan"), float("inf"), "3"):
            with self.subTest(value=x):
                self.d["items"]["answer-unit-1"]["points"] = x
                with self.assertRaises(ValueError):
                    assess(self.d)

    def test_bad_inputs(self):
        def cases():
            yield "answer leak", lambda d: one(d, "stem").update(text="【答案】C")
            yield "answer key", lambda d: d["items"]["answer-unit-1"].update(answer="F")
            yield (
                "analysis status",
                lambda d: d["items"]["answer-unit-1"].update(analysis_status="missing"),
            )
            yield (
                "blank answer",
                lambda d: d["items"]["answer-unit-1"].update(answer=" "),
            )
            yield "wrong options", lambda d: one(d, "option").update(text="D. 前项")
            yield (
                "missing choice",
                lambda d: (d["flow"].remove(one(d, "option")), refresh(d)),
            )
            yield "wrong parent", lambda d: one(d, "stem").update(question=3)
            yield "wrong group", lambda d: one(d, "stem").update(group="g3")
            yield (
                "duplicate mark",
                lambda d: one(d, "stem").update(text="问（3分）（3分）"),
            )
            yield "duplicate order", lambda d: one(d, "stem").update(order=1)
            yield "repeated id", lambda d: one(d, "stem").update(id="f1")
            yield (
                "missing material",
                lambda d: d["items"]["answer-unit-1"].update(material_refs=["x"]),
            )
            yield "legacy", lambda d: d.update(format_version="1.4.0")
            yield "bad structure", lambda d: d.update(schema="other")
            yield "incorrect total", lambda d: d["paper"].update(total_score=19)
            yield (
                "too many points",
                lambda d: d["items"]["answer-unit-1"].update(points=4),
            )
            yield (
                "incorrect parent sum",
                lambda d: one(d, "parent").update(text="2. 填空（5分）"),
            )
            yield (
                "incorrect metadata",
                lambda d: one(d, "meta").update(text="总分：33分"),
            )
            yield (
                "unsafe asset",
                lambda d: d["assets"]["demo"].update(data="https://invalid.invalid/"),
            )
            yield "broken asset", lambda d: d["assets"]["demo"].update(sha256="0" * 64)
            yield (
                "broken anchor",
                lambda d: one(d, "image")["anchor"].update(after="f1"),
            )
            yield "bad table", lambda d: one(d, "table")["rows"].append(["仅一格"])
            yield (
                "bad cell",
                lambda d: one(d, "table")["rows"].append(["【答案】", "泄露"]),
            )

        for key, alter in cases():
            with self.subTest(key=key):
                d = enriched(fixture())
                alter(d)
                with self.assertRaises(ValueError):
                    assess(d)


class Extensions(unittest.TestCase):
    def test_parent_total_without_invented_part_scores(self):
        d = remove_scores(fixture())
        d["question_scores"] = {"1": 3, "2": 4, "3": 5, "4": 3, "5": 5}
        d["section_scores"] = [{"section": one(d, "section")["id"], "score": 12}]
        _, r = assess(d)
        self.assertEqual(
            (r["total"], r["question_sum"], r["known_sum"], r["unknown_count"]),
            (20, 20, 16, 2),
        )
        for row in r["entries"]:
            if row["question"] == 2:
                self.assertIsNone(row["points"])

    def test_wrong_score_tables(self):
        d = fixture()
        sec = one(d, "section")["id"]
        for x in (
            {"question_scores": {"2": 8}},
            {"question_scores": {"22": None}},
            {"question_scores": {"2": True}},
            {"section_scores": [dict(section=sec, score=8)]},
            {"section_scores": [dict(section=sec, score=12)] * 2},
        ):
            with self.subTest(data=x), self.assertRaises(ValueError):
                assess({**d, **x})

    def test_sentence_bank_is_a_choice_set(self):
        d = fixture()
        v = d["items"]["answer-unit-5"]
        v["response"] = dict(kind="choice", count=6, select=2)
        assess(d)
        for k in ("count", "select"):
            bad = copy.deepcopy(d)
            bad["items"]["answer-unit-5"]["response"][k] += 1
            with self.assertRaises(ValueError):
                assess(bad)
        for answer in ["AA", "G", "ABC"]:
            v["answer"] = answer
            with self.assertRaises(ValueError):
                assess(d)

    def test_blank_after_score(self):
        d = fixture()
        one(d, "stem")["text"] = "文中可以直接说明水位变化的一项是(3分)\t(　　)"
        self.assertEqual(assess(d)[1]["entries"][0]["displayed"], 3)
        one(d, "stem")["text"] = "文中可以直接说明水位变化的一项是(4分)\t(　　)"
        with self.assertRaises(ValueError):
            assess(d)

    def test_joint_blank_marks(self):
        d = remove_scores(fixture())
        one(d, "parent")["text"] = "2. 根据材料填空。（每空2分，共4分）"
        for b in d["flow"]:
            if b.get("question") == 2 and b["kind"] == "stem":
                b["text"] = "据原文填入{{visual:space|blank|　　　　}}。"
        _, r = assess(d)
        self.assertEqual(r["known_sum"], 4)
        self.assertEqual(r["unknown_count"], 4)
        self.assertIsNone(r["total"])

    def test_supplement_kept_out_of_student_pages(self):
        d = fixture()
        d["assets"] = enriched(fixture())["assets"]
        d["teacher_supplements"] = [
            dict(
                group="g1",
                role="teaching_figure",
                blocks=[{"text": "水位变化示意"}],
                asset="demo",
            )
        ]
        d["items"]["answer-unit-4"]["answer_type"] = "sample"
        for mode in MODES:
            data, r, _ = render(d, mode)
            with fitz.open(stream=data["pdf"], filetype="pdf") as pdf:
                s = "".join(p.get_text() for p in pdf)
                self.assertEqual(s.count("水位变化示意"), int(mode != "student"))
                self.assertEqual(
                    sum(len(p.get_images()) for p in pdf), int(mode != "student")
                )
                if mode == "end":
                    self.assertTrue(r["print"]["student_comparison"]["equal"])
        with self.assertRaises(ValueError):
            assess(enriched(d))

    def test_side_figure_in_answer_position(self):
        d = enriched(fixture())
        row = one(d, "image")
        d["flow"].remove(row)
        stem = next(
            b for b in d["flow"] if b["kind"] == "stem" and b.get("question") == 2
        )
        row.update(item=stem["item"], question=2, composition="left_of_stem")
        row["anchor"].update(after=stem["id"], width_ratio_of_text=0.19)
        d["flow"].insert(d["flow"].index(stem) + 1, row)
        refresh(d)
        for mode in MODES:
            data, r, _ = render(d, mode)
            self.assertEqual(r["print"]["images"], 1)
            self.assertEqual(r["word"]["images"], 1)
        row["break_before"] = True
        with self.assertRaises(ValueError):
            assess(d)

    def test_body_change_blocks_teacher_release(self):
        from unittest.mock import patch

        from checks import check_student_pages

        def fail(*args):
            raise ValueError("版面发生变化")

        with (
            tempfile.TemporaryDirectory() as td,
            patch("paiban.check_student_pages", side_effect=fail),
        ):
            with self.assertRaisesRegex(ValueError, "发生变化"):
                publish(root / "assets/mini.dex.json", td, "end")
            self.assertFalse(list(Path(td).iterdir()))
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.pdf"
            g = Path(td) / "b.pdf"
            f.write_bytes(render(fixture(), "student")[0]["pdf"])
            b = render(fixture(), "end")[0]["pdf"]
            with fitz.open(stream=b, filetype="pdf") as doc:
                doc[0].draw_rect((90, 95, 150, 150), fill=(0, 0, 0))
                doc.save(g)
            with self.assertRaisesRegex(ValueError, "不同"):
                check_student_pages(f, g, 2, 66, 790)

    def test_no_answer_leak_via_teacher_figure(self):
        d = enriched(fixture())
        d["assets"]["teacher"] = d["assets"]["demo"].copy()
        d["teacher_supplements"] = [
            dict(group="g1", blocks=[dict(text="教师看图")], asset="teacher")
        ]
        with self.assertRaises(ValueError):
            assess(d)

    def test_numbering_without_source_mutation(self):
        d = fixture()
        second = next(
            x
            for x in d["flow"]
            if x["kind"] == "section" and x["text"].startswith("二、")
        )
        second["text"] = second["text"].replace("二、", "四、")
        fixed, r = assess(d)
        self.assertIn("H01", [e["rule"] for e in r["edits"]])
        self.assertTrue(second["text"].startswith("四、"))
        self.assertTrue(any(x["text"].startswith("二、") for x in fixed["flow"]))


class Print(unittest.TestCase):
    def test_offline_and_repeatable(self):
        with patch(
            "socket.socket.connect",
            side_effect=AssertionError("unexpected network connection"),
        ):
            a = render(fixture())
            b = render(fixture())
        self.assertEqual(a[0], b[0])
        self.assertEqual(a[1], b[1])

    def test_table_and_image(self):
        files, receipt, _ = render(enriched(fixture()))
        self.assertEqual(receipt["print"]["images"], 1)
        self.assertEqual(receipt["print"]["marks"]["slot"], 1)
        self.assertEqual(len(Document(io.BytesIO(files["docx"])).tables), 1)

    def test_printed_answers(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                files, receipt, _ = render(fixture(), mode)
                with fitz.open(stream=files["pdf"], filetype="pdf") as doc:
                    s = "".join(p.get_text() for p in doc)
                    if mode == "end":
                        self.assertIn(
                            "参考答案与解析",
                            doc[receipt["print"]["answer_pages"][0][0] - 1].get_text(),
                        )
                w = "".join(
                    p.text for p in Document(io.BytesIO(files["docx"])).paragraphs
                )
                for data in (s, w):
                    t = re.sub(r"\s+", "", data)
                    self.assertNotIn("answer-unit-", t)
                    self.assertEqual("短线的位置固定" in t, mode != "student")
                    if mode != "student":
                        self.assertTrue(t.index("D.云的移动") < t.index("1答案C"))
                        self.assertEqual(
                            t.index("1答案C") < t.index("2.根据材料"), mode == "inline"
                        )
                        self.assertTrue(t.index("2（1）答案") < t.index("2（2）答案"))
                        self.assertTrue(t.index("而行") < t.index("4答案BD"))
                self.assertLessEqual(receipt["print"]["max_box_error_px_600"], 1)

    def test_no_outputs_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "input.dex.json"
            raw = fixture()
            raw["paper"]["total_score"] = 1
            bad.write_text(json.dumps(raw))
            out = Path(td) / "export"
            with self.assertRaises(ValueError):
                publish(bad, out)
            self.assertFalse(out.exists())

    def test_tamper_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            path = root / "assets/mini.dex.json"
            f = publish(path, td)[0][-1]
            self.assertTrue(verify(f, fixture())["passed"])
            with self.assertRaises(ValueError):
                publish(path, td)
            other = fixture()
            other["paper"]["title"] = "新标题"
            with self.assertRaises(ValueError):
                verify(f, other)
            pdf = next(Path(td).glob("*.pdf"))
            pdf.write_bytes(pdf.read_bytes() + b"changed")
            with self.assertRaises(ValueError):
                verify(f)

    def test_rollback(self):
        with tempfile.TemporaryDirectory() as td:

            def fail():
                raise ValueError("verification failed")

            with self.assertRaises(ValueError):
                write_new({"x.txt": b"new"}, td, fail)
            self.assertFalse(list(Path(td).iterdir()))


if __name__ == "__main__":
    unittest.main()
