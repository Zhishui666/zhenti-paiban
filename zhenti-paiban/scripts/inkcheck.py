"""Visual checks of re-opened PDFs, in addition to the text stream and mark counts."""

from collections import Counter

import fitz
import numpy as np


def box_ink(page, r, pen, dpi=600):
    # Crop with margin. Detect four frame edges independently, remove frame, then measure the glyph.
    z = dpi / 72
    pix = page.get_pixmap(
        matrix=fitz.Matrix(z, z),
        clip=r + (-0.7, -0.7, 0.7, 0.7),
        colorspace=fitz.csGRAY,
        alpha=False,
    )
    ink = (
        np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width) < 140
    )
    xs = np.where(ink.sum(0) > 0.78 * z * r.height)[0]
    ys = np.where(ink.sum(1) > 0.78 * z * r.width)[0]
    if len(xs) < 2 or len(ys) < 2:
        raise ValueError("断句框边线不完整")
    x1, x2 = map(int, (xs.min(), xs.max()))
    y1, y2 = map(int, (ys.min(), ys.max()))
    if (
        abs(x2 - x1 + 1 - z * (r.width + pen)) > 2
        or abs(y2 - y1 + 1 - z * (r.height + pen)) > 2
    ):
        raise ValueError("断句框宽高偏差")
    dx = round(pen * z) + 2
    core = ink[y1 + dx : y2 + 1 - dx, x1 + dx : x2 + 1 - dx]
    yy, xx = np.where(core)
    if not len(xx):
        raise ValueError("断句框中字母丢失")
    ax, ay = (
        float(x.min() + x.max() + 1 - m) / 2
        for x, m in [(xx, core.shape[1]), (yy, core.shape[0])]
    )
    pad = int(
        min(
            xx.min(),
            yy.min(),
            core.shape[1] - 1 - xx.max(),
            core.shape[0] - 1 - yy.max(),
        )
    )
    return ax, ay, pad


def event_check(page, ev, drawings, errors, centers):
    dec = Counter()
    # Never use the same path twice. Table borders (0.45 pt) and the middle-dot symbol are separate.
    cand = list(drawings)
    for e in ev:
        k = e["kind"]
        x = e["x"]
        y = e["y"]
        w = e["w"]
        h = e["h"]
        op = "re" if k == "box" else "c" if k in ("wave", "dot") else "l"
        count = 2 * e["cycles"] if k == "wave" else 4 if k == "dot" else 1
        expect = h * 4 / 3 if k == "wave" else h
        for j, d in enumerate(cand):
            r = d["rect"]
            q = d["items"]
            if (
                len(q) != count
                or q[0][0] != op
                or abs((d.get("width") or 0) - e["pen"]) > 0.002
            ):
                continue
            if (
                max(
                    abs(r.x0 - x),
                    abs(r.width - w),
                    abs(r.height - expect),
                    abs((r.y0 + r.y1) / 2 - y),
                )
                > 0.004
            ):
                continue
            if k == "wave":
                step = w / count
                if any(
                    seg[0] != "c"
                    or max(
                        abs(seg[1].y - y),
                        abs(seg[4].y - y),
                        abs(seg[2].y - y - (-1) ** (i + 1) * 2 * h / 3),
                        abs(seg[3].y - seg[2].y),
                        abs(seg[1].x - x - i * step),
                        abs(seg[4].x - x - (i + 1) * step),
                    )
                    > 0.005
                    for i, seg in enumerate(q)
                ):
                    errors.append(("波形异常", page.number + 1))
            if k == "box":
                try:
                    dx, dy, pad = box_ink(page, r, e["pen"])
                    centers.append([page.number + 1, e["char"], dx, dy, pad])
                    if max(abs(dx), abs(dy)) > 1 or pad < 1:
                        errors.append(("框字偏心或触框", centers[-1]))
                except ValueError as exc:
                    errors.append((str(exc), page.number + 1, e["char"]))
            if k == "slot":
                # Actual ink centre above the baseline. Do not count the line itself as a glyph.
                z = 600 / 72
                size = e["size"]
                pix = page.get_pixmap(
                    matrix=fitz.Matrix(z, z),
                    clip=fitz.Rect(x, y - size * 1.04, x + w, y - 0.45),
                    colorspace=fitz.csGRAY,
                )
                a = (
                    np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                        pix.height, pix.width
                    )
                    < 140
                )
                xx = np.where(a.any(0))[0]
                if (
                    not len(xx)
                    or abs(
                        (int(xx.min()) + int(xx.max()) + 1) / 2
                        + pix.x
                        - z * (x + w / 2)
                    )
                    > 1.2
                ):
                    errors.append(("标号空丢字或偏心", page.number + 1, e["char"]))
            cand.pop(j)
            dec[k] += 1
            break
        else:
            errors.append(
                ("实绘组件缺失或变形", page.number + 1, k, round(x, 1), round(y, 1))
            )
    for d in cand:
        if d["items"] and (
            d["items"][0][0] == "l"
            or d["items"][0][0] == "re"
            and abs((d["width"] or 0) - 0.45) > 0.002
            or d["items"][0][0] == "c"
            and d["type"] != "f"
        ):
            errors.append(("未登记标记", page.number + 1))
    return dec
