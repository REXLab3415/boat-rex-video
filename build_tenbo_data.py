#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""厳選5Rの展望: その日のサイトの保存ページから、「イン逃げられない⁇ TOP5」の5レースと、
各レースの「確率(中)〜(低)・18点」の買い目を読み、tenbo/日付.json に保存する。
  ・公式サイトにはアクセスしない(保存ページを読むだけ)
  ・買い目は、先頭が1でも切らない(18点そのまま)
  ・すでに tenbo/日付.json があれば、作り直さない(7:00の更新で内容が変わっても、最初に決めたものを使う)。--force のときだけ作り直す
  ・5レースがそろわない・18点がそろわない・ぼかし表示(本物でない)の日は、保存せず、終了コード2で止まる
使い方: python build_tenbo_data.py --date 20261207 --bsp 非公開側のフォルダ [--force]
        (--archive でtar.gzを直接指定する試験もできる)
"""
import argparse
import html as H
import io
import json
import os
import re
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP_NAME = "イン逃げられない⁇"
BAND_NAME = "確率(中)〜(低)"
NPICK = 18


class DataError(Exception):
    pass


def _tar_members(path):
    out = {}
    with tarfile.open(path, "r:gz") as t:
        for m in t.getmembers():
            if m.isfile():
                out[os.path.basename(m.name)] = t.extractfile(m).read().decode("utf-8")
    return out


def parse_top5(index_html):
    """index.html の「イン逃げられない⁇ TOP5」の枠から、[(順位, 場名, R, 出力ファイル名)] を順位順に返す"""
    i = index_html.find(TOP_NAME)
    if i < 0:
        raise DataError("トップに「イン逃げられない⁇」の枠がありません")
    j = index_html.find('<div class="tk">', i)
    end = j if j > 0 else len(index_html)
    block = index_html[i:end]
    items = re.findall(r'<a class="tr" href="([^"]+)"><span class="rk[^"]*">(\d+)</span><span class="w">([^<]+)</span>', block)
    if len(items) != 5:
        raise DataError(f"TOP5が5件ではありません({len(items)}件)")
    out = []
    for href, rk, name in items:
        m = re.fullmatch(r"(.+?)ボート(\d+)R", H.unescape(name).strip())
        if not m:
            raise DataError(f"レース名を読めません: {name}")
        out.append((int(rk), m.group(1), int(m.group(2)), href))
    if sorted(x[0] for x in out) != [1, 2, 3, 4, 5]:
        raise DataError("順位が1〜5になっていません")
    return sorted(out)


def parse_picks(race_html, venue, no):
    """レースのページから「確率(中)〜(低)」の買い目(18点)を、並びのまま返す"""
    if race_html.count(BAND_NAME) != 1:
        raise DataError(f"{venue}{no}R: 「{BAND_NAME}」の枠が1つではありません")
    t = re.search(r"<title>([^<]*)</title>", race_html)
    title = H.unescape(t.group(1)) if t else ""
    want = f"{venue} {no}R " if no != 1 else f"{venue} "
    if not title.startswith(want):
        raise DataError(f"{venue}{no}R: ページの見出し({title[:20]})が、レースと合いません")
    i = race_html.find(BAND_NAME)
    k = race_html.find('<div class="bt-c">', i)
    e = race_html.find("</div>", k)
    if k < 0 or e < 0:
        raise DataError(f"{venue}{no}R: 買い目の枠を読めません")
    spans = re.findall(r'<span class="(cb[^"]*)">([^<]*)</span>', race_html[k:e])
    if any(c != "cb" for c, _ in spans):
        raise DataError(f"{venue}{no}R: 買い目がぼかし表示です(本物ではありません)")
    picks = [s.strip() for _, s in spans]
    if len(picks) != NPICK or len(set(picks)) != NPICK or not all(re.fullmatch(r"[1-6]-[1-6]-[1-6]", p) for p in picks):
        raise DataError(f"{venue}{no}R: 買い目が18点そろっていません({len(picks)}点)")
    for p in picks:
        a = p.split("-")
        if len(set(a)) != 3:
            raise DataError(f"{venue}{no}R: 買い目の形が正しくありません({p})")
    return picks


def build(date, files):
    if "index.html" not in files:
        raise DataError("保存ページに index.html がありません")
    races = []
    for rk, venue, no, href in parse_top5(files["index.html"]):
        saved = json.loads(files.get("tenbo_picks.json", "{}")).get(f"{os.path.basename(href)[:2]}-{no}")
        if saved:                                   # サイトに買い目を出さないので、控えから読む
            if len(set(saved)) != NPICK or not all(re.fullmatch(r"([1-6])-(?!\1)([1-6])-(?!\1|\2)[1-6]", p) for p in saved):
                raise DataError(f"{venue}{no}R: 控えの買い目が正しくありません")
            races.append({"rank": rk, "venue": venue, "no": no, "picks": saved})
            continue
        if href not in files:
            raise DataError(f"{venue}{no}R のページ({href})が保存ページにありません")
        races.append({"rank": rk, "venue": venue, "no": no, "picks": parse_picks(files[href], venue, no)})
    return {"date": date, "band": BAND_NAME, "races": races}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="例 20261207(レースの日)")
    ap.add_argument("--bsp", default="", help="非公開側(boat-scenario-pro)を取り出したフォルダ")
    ap.add_argument("--archive", default="", help="試験用: tar.gz を直接指定")
    ap.add_argument("--out", default=os.path.join(HERE, "tenbo"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"\d{8}", a.date):
        print("::error::日付は 20261207 の形で指定してください")
        return 1
    dest = os.path.join(a.out, f"{a.date}.json")
    if os.path.exists(dest) and not a.force:
        print(f"::notice::tenbo/{a.date}.json は、もうあります。作り直しません(最初に決めたものを使います)")
        return 0
    arc = a.archive or os.path.join(a.bsp, "news_data", "archive", f"{a.date[:4]}-{a.date[4:6]}-{a.date[6:]}.tar.gz")
    if not os.path.exists(arc):
        print(f"::error title=保存ページがありません::{arc}")
        return 2
    try:
        data = build(a.date, _tar_members(arc))
    except DataError as e:
        print(f"::error title=展望の材料を作れません::{e}")
        return 2
    os.makedirs(a.out, exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"[ok] {dest}: " + " / ".join(f"{r['rank']}位 {r['venue']}{r['no']}R" for r in data["races"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
