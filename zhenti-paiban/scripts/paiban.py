#!/usr/bin/env python3
"""Offline DEX 1.5 CLI and the shared, fail-closed publication entry point."""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from checks import check_mapping, check_print, check_student_pages, check_word
from flow15 import MODES, to_view
from ledger import assess
from source15 import fingerprint, need, read, sha

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parent
SUFFIX = {"student": "学生版", "end": "教师版", "inline": "教师版-题后"}
FORMATS = {"both": ("pdf", "docx"), "pdf": ("pdf",), "docx": ("docx",)}


def identity():
    files = sorted(
        [
            *ROOT.glob("*.py"),
            ROOT / "settings.json",
            ROOT / "components.json",
            ROOT / "blocks.json",
        ]
    )
    return fingerprint({p.name: sha(p.read_bytes()) for p in files})


def stable_docx(path):
    # Stable ZIP metadata makes a repeat run byte-identical on a fixed toolchain.
    out = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(info, src.read(name))
    path.write_bytes(out.getvalue())


def render(raw, mode="student"):
    """Only validated artifacts leave the temporary, unexposed workspace."""
    from paper import Book
    from word import create

    need(mode in MODES, "版本无效")
    d, report = assess(raw)
    before = identity()
    with tempfile.TemporaryDirectory(prefix="exam-") as tmp:
        root = Path(tmp)
        j = root / "view.json"
        pdf = root / "exam.pdf"
        docx = root / "exam.docx"
        view = to_view(d, report, mode, root)
        check_mapping(d, view)
        j.write_text(json.dumps(view, ensure_ascii=False), encoding="utf8")
        book = Book(view, "class", root)
        book.save(pdf, stage=True)
        checks = check_print(pdf, j, view)
        if mode == "end":
            other = to_view(d, report, "student", root)
            check_mapping(d, other)
            student = root / "body.pdf"
            Book(other, "class", root).save(student, trace=False, stage=True)
            checks["student_comparison"] = check_student_pages(
                student, pdf, checks["answer_pages"][0][0], book.top, book.foot
            )
        create(j, docx)
        stable_docx(docx)
        word = check_word(docx, view)
        need(
            identity() == before and fingerprint(raw) == report["source"],
            "输入或排版代码在作业期间变更",
        )
        blobs = {"pdf": pdf.read_bytes(), "docx": docx.read_bytes()}
        summary = {
            k: report[k]
            for k in (
                "scope",
                "questions",
                "items",
                "declared_total",
                "total",
                "computed",
                "known_sum",
                "question_sum",
                "question_unknown",
                "known_count",
                "unknown_count",
                "state",
            )
        }
        receipt = dict(
            version=VERSION,
            engine=before,
            source=report["source"],
            mode=mode,
            score=summary,
            corrections=len(report["edits"]),
            print=checks,
            word=word,
            passed=True,
        )
        return blobs, receipt, report


def check_name(name):
    need(
        name
        and len(name) <= 200
        and name not in (".", "..")
        and Path(name).name == name
        and not any(c in name for c in '\x00\r\n/\\:*?"<>|'),
        "无效的输出名",
    )
    return name


def pack(blobs, receipt, name, fmt="both"):
    name = check_name(name)
    files = {name + "." + ext: blobs[ext] for ext in FORMATS[fmt]}
    proof = dict(receipt, files={n: sha(data) for n, data in files.items()})
    files[name + "-验收.json"] = (
        json.dumps(proof, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf8")
    return files


def verify(receipt, raw=None):
    p = Path(receipt)
    need(not p.is_symlink(), "验收文件不能是符号链接")
    proof = read(p)
    need(
        proof["engine"] == identity()
        and proof["passed"] is True
        and proof["mode"] in MODES,
        "验收状态无效或引擎已更新，请重新排版",
    )
    need(proof["files"] and p.name.endswith("-验收.json"), "验收不完整")
    need(
        proof.get("version") == VERSION
        and proof.get("print", {}).get("errors") == 0
        and proof["print"].get("unmatched") == 0,
        "验收报告记录有异常",
    )
    need(
        set(proof.get("score", {}))
        == {
            "scope",
            "questions",
            "items",
            "declared_total",
            "total",
            "computed",
            "question_sum",
            "question_unknown",
            "known_sum",
            "known_count",
            "unknown_count",
            "state",
        },
        "缺少分值验收记录",
    )
    if raw is not None:
        need(fingerprint(raw) == proof["source"], "DEX 版本已变化")
        d, report = assess(raw)
        need(all(report[k] == v for k, v in proof["score"].items()), "分值复核失败")
        if proof["mode"] != "student":
            need(report["answers"] == report["items"], "原卷答案缺失")
    if proof["mode"] == "end":
        compared = proof["print"].get("student_comparison", {})
        need(
            compared.get("equal") is True
            and compared.get("dpi") == 300
            and compared.get("pages") == proof["print"]["answer_pages"][0][0] - 1,
            "缺少师生卷题面一致性校验",
        )
    for name, digest in proof["files"].items():
        expected = p.name.removesuffix("-验收.json")
        need(
            name in (expected + ".docx", expected + ".pdf"), "文件清单与验收文件不匹配"
        )
        f = p.parent / check_name(name)
        need(
            not f.is_symlink() and f.is_file() and sha(f.read_bytes()) == digest,
            "文件缺失或验收后发生变化 " + name,
        )
    return proof


def write_new(files, dest, verify_fn=None):
    dest = Path(dest)
    made = []
    need(
        not any(
            (dest / check_name(k)).exists() or (dest / k).is_symlink() for k in files
        ),
        "目标已存在，另选输出目录",
    )
    dest.mkdir(parents=True, exist_ok=True)
    try:
        for n, b in files.items():
            f = dest / n
            with f.open("xb") as stream:
                made.append(f)
                stream.write(b)
            need(sha(f.read_bytes()) == sha(b), "回读与输出内容不同")
        if verify_fn:
            verify_fn()
    except BaseException:
        for f in reversed(made):
            f.unlink(missing_ok=True)
        raise
    return made


def publish(path, out, mode="student", fmt="both", name=None):
    src = Path(path)
    raw = read(src)
    out = Path(out)
    name = check_name(name or (src.stem.removesuffix(".dex") + "-" + SUFFIX[mode]))
    blobs, receipt, report = render(raw, mode)
    files = pack(blobs, receipt, name, fmt)
    need(fingerprint(read(src)) == receipt["source"], "运行时输入已改变，请重试")
    targets = write_new(
        files, out, lambda: verify(out / (name + "-验收.json"), read(src))
    )
    return targets, receipt, report


def describe(report):
    r = report

    def fmt(x):
        return "未给出" if x is None else str(x)

    return (
        f"{r['questions']} 道母题，{r['items']} 个作答项。"
        + ("满分 " + fmt(r["total"]) + "，" if r["scope"] == "paper" else "节选，")
        + f"已知母题合计 {fmt(r['question_sum'])}，"
        + f"已知小分合计 {fmt(r['known_sum'])}，{r['unknown_count']} 项分值为空。"
        + f"答案 {r['answers']} 项，解析 {r['analyses']} 项，校订 {len(r['edits'])} 处。"
    )


def add_options(ap):
    ap.add_argument("--teacher", action="store_true", help="教师版，默认卷末答案")
    ap.add_argument(
        "--answers",
        "--answer-position",
        choices=["end", "inline"],
        help="指定教师答案位置，end 卷末，inline 题后",
    )
    ap.add_argument("--format", choices=list(FORMATS), default="both")
    ap.add_argument("-o", "--out", type=Path, default=Path("builds"))


def cli():
    p = argparse.ArgumentParser(description="真题排版 · DEX 1.5 离线排印")
    p.add_argument("action", choices=["check", "build", "verify"])
    p.add_argument("file", type=Path)
    p.add_argument("--source", type=Path, help="复验时绑定的原始 DEX")
    p.add_argument("--json", action="store_true", help="输出核对记录")
    add_options(p)
    a = p.parse_args()
    if a.action == "verify":
        verify(a.file, read(a.source) if a.source else None)
        print("已核验输出摘要及引擎版本。")
        return
    mode = a.answers or ("end" if a.teacher else "student")
    if a.action == "check":
        d, report = assess(read(a.file))
        with tempfile.TemporaryDirectory() as tmp:
            check_mapping(d, to_view(d, report, mode, tmp))
    else:
        files, receipt, report = publish(a.file, a.out, mode, a.format)
        if not a.json:
            print(
                MODES[mode] + "　" + str(receipt["print"]["pages"]) + " 页",
                *files,
                sep="\n",
            )
    print(
        json.dumps(report, ensure_ascii=False, indent=2) if a.json else describe(report)
    )


if __name__ == "__main__":
    try:
        cli()
    except Exception as e:
        sys.exit("未通过检查，停止导出。" + str(e))
