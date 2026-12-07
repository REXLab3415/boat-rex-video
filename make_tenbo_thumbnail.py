#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""展望動画のサムネイル(1280x720のJPEG)を作る。 python make_tenbo_thumbnail.py --date 20261208 --out out → out/tenbo_thumbnail_20261208.jpg
答え合わせ動画のサムネイル(make_thumbnail.py)と同じ作り(同じ背景・同じキャスター・同じ文字の並び)。作れなくても、投稿は止めない。"""
import argparse
import json
import os
import sys

import casters

HERE = os.path.dirname(os.path.abspath(__file__))
LIMIT = 1_900_000


def build(date, out):
    m, d = int(date[4:6]), int(date[6:])
    data = {"dateLabel": f"{m}/{d}"}
    with open(os.path.join(HERE, "tenbo_thumbnail_template.html"), encoding="utf-8") as f:
        html = f.read()
    caster = casters.read_used(out, date) or casters.pick_for_date(date)
    cbase = os.path.join(casters.asset_dir(caster), "caster_base.png").replace(os.sep, "/")
    html = html.replace("__ASSETS__/caster_base.png", "file://" + cbase)
    html = html.replace("__ASSETS__", "file://" + os.path.join(HERE, "assets").replace(os.sep, "/"))
    html = html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False))
    os.makedirs(out, exist_ok=True)
    html_path = os.path.join(out, "tenbo_thumbnail.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)
    jpg = os.path.join(out, f"tenbo_thumbnail_{date}.jpg")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 720})
        pg.goto("file://" + os.path.abspath(html_path))
        pg.wait_for_function("document.fonts.ready.then(()=>true)")
        pg.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)")
        for q in (92, 85, 75, 65):
            pg.screenshot(path=jpg, type="jpeg", quality=q)
            if os.path.getsize(jpg) <= LIMIT:
                break
        b.close()
    print(f"[thumbnail] {jpg} ({os.path.getsize(jpg) / 1e3:.0f} KB) キャスター={caster['id']}")
    return jpg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args()
    build(a.date, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
