"""Use licensed local TrueType fonts. No downloads or bundled typefaces."""

import json
import os
from functools import lru_cache
from glob import glob
from pathlib import Path

KEYS = {
    "song": "华文宋体",
    "bold": "宋粗",
    "hei": "黑体",
    "kai": "华文楷体",
    "latin": "西文",
}


@lru_cache(None)
def fonts():
    mac = "/System/Library/Fonts/"
    win = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts") + "/"
    ar = "/usr/share/fonts/truetype/arphic/"
    chosen = {}

    def pick(key, *choices):
        for path, index in choices:
            if Path(path).is_file():
                chosen[KEYS[key]] = (str(path), index)
                break

    pick(
        "song",
        (mac + "Supplemental/Songti.ttc", 6),
        (win + "simsun.ttc", 0),
        (ar + "uming.ttc", 0),
        (ar + "ukai.ttc", 0),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    )
    pick(
        "hei",
        (mac + "STHeiti Medium.ttc", 1),
        (win + "simhei.ttf", 0),
        (win + "msyh.ttc", 0),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    )
    pick("bold", (mac + "Supplemental/Songti.ttc", 1), (win + "msyhbd.ttc", 0))
    pick(
        "kai",
        *[
            (f, 0)
            for f in sorted(glob("/System/Library/AssetsV2/*/*/AssetData/Kaiti.ttc"))
        ],
        (mac + "Supplemental/Kaiti.ttc", 0),
        (win + "simkai.ttf", 0),
        (ar + "ukai.ttc", 0),
    )
    pick(
        "latin",
        (mac + "Supplemental/Times New Roman.ttf", 0),
        (win + "times.ttf", 0),
        ("/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 0),
    )
    if os.getenv("ZHENTI_FONTS"):
        path = Path(os.environ["ZHENTI_FONTS"]).expanduser()
        for key, spec in json.loads(path.read_text(encoding="utf-8")).items():
            name, index = (spec, 0) if isinstance(spec, str) else spec
            target = (path.parent / Path(name).expanduser()).resolve()
            if not target.is_file():
                raise ValueError("找不到本地字体 " + key)
            chosen[KEYS[key]] = (str(target), index)
    song = chosen.get(KEYS["song"])
    if song:
        for name, fallback in [
            ("hei", song),
            ("kai", song),
            ("bold", chosen.get(KEYS["hei"], song)),
            ("latin", song),
        ]:
            chosen.setdefault(KEYS[name], fallback)
    return chosen


def word_families():
    from fontTools.ttLib import TTFont

    result = {}
    for key, name in KEYS.items():
        path, n = fonts()[name]
        with TTFont(path, fontNumber=n, lazy=True) as font:
            result[key] = (
                font["name"].getDebugName(1) or font["name"].getBestFamilyName()
            )
    return result
