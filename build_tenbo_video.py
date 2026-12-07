#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BOAT REX PRO 「○月○日の厳選5Rの展望」動画ビルダー  ※公開リポジトリ(boat-rex-video)用
材料: tenbo/日付.json(その日の厳選5Rと、各18点の買い目) ・ 前日の答え合わせ用に tenbo/前日.json と days/前日.json
流れ: 台本(冒頭 → 5レースの紹介 → 前日の答え合わせ → 5位〜1位の買い目 → 最後) → 音声 → 口パク → 撮影 → mp4 → タイトル・概要欄
声・口パク・キャスター・背景は、既存の build_video.py / casters.py / assets を、そのまま使う(既存のファイルは変えない)。
使い方: python build_tenbo_video.py --date 20261208 --voice voicevox --out out
        確認用: --voice dummy(無音)     静止画だけ: --stills 3,10
"""
import argparse
import collections
import datetime
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import build_video as V  # noqa: E402
import casters  # noqa: E402
import build_allrace_video as A  # noqa: E402  (seg_fractions・サイトのトップ画面の撮影・チャプターの部品)

NPICK = 18
BAND_LABEL = "確率(中)〜(低)"
MIN_DUR = {"opening": 5.0, "list": 5.0, "kekka": 8.0, "tenbo": 7.0, "ending": 5.0}
BASE_TAGS = ["競艇", "ボートレース", "ボートレース予想", "展望", "厳選5R", "3連単", "買い目", "BOAT REX PRO"]
MIN_CHAPTER = 10
TENBO_SPEED = 1.20      # 買い目を読み上げる部分(5レース)だけの速さ(ふだんは1.05。大きいほど速い)
TENBO_PAUSE = 0.6       # 同じ部分の、点と点の間の無音の長さ(ふだんを1.0とした割合。小さいほど詰まる)


class FastVoice(V.Voice):
    """買い目の読み上げ(fast=True のとき)だけ、速さを上げ、間(ま)を詰める。既存の build_video.py は変えない。
    合成に渡す計画表(q)を、その場で書き換える。q は口パクの計算にもそのまま使われるので、声と口は、ずれない。"""
    fast = False

    def _post(self, path, body=None):
        if self.fast and path.startswith("/synthesis") and isinstance(body, dict):
            body["speedScale"] = TENBO_SPEED
            for ap in body.get("accent_phrases", []):
                pm = ap.get("pause_mora")
                if pm:
                    pm["vowel_length"] = pm["vowel_length"] * TENBO_PAUSE
        return super()._post(path, body)


def seg_fractions_fast(voice, segs, fast):
    """各文の開始位置(0〜1)。fast のときは、間を詰めた長さで数える(買い目が光るタイミングを、声に合わせるため)"""
    if not fast or voice.mode != "voicevox":
        return A.seg_fractions(voice, segs)
    import urllib.parse as _u
    ds = []
    for t in segs:
        q = json.loads(voice._post(f"/audio_query?text={_u.quote(voice._spoken(t))}&speaker={voice.speaker}"))
        for ap in q["accent_phrases"]:
            if ap.get("pause_mora"):
                ap["pause_mora"]["vowel_length"] *= TENBO_PAUSE
        ds.append(A.q_total(q))
    tot = sum(ds) or 1.0
    out, c = [], 0.0
    for d in ds:
        out.append(c / tot)
        c += d
    return out


def prev_date(date):
    d = datetime.date(int(date[:4]), int(date[4:6]), int(date[6:])) - datetime.timedelta(days=1)
    return d.strftime("%Y%m%d")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check_tenbo(t, date):
    """展望の材料が、そろっているか(そろっていなければ、止める)"""
    if t.get("date") != date:
        raise SystemExit(f"::error::tenbo/{date}.json の日付({t.get('date')})が違います")
    rs = t.get("races", [])
    if len(rs) != 5 or sorted(r["rank"] for r in rs) != [1, 2, 3, 4, 5]:
        raise SystemExit("::error::厳選5Rが5レースそろっていません")
    for r in rs:
        p = r["picks"]
        if len(p) != NPICK or len(set(p)) != NPICK:
            raise SystemExit(f"::error::{r['venue']}{r['no']}R の買い目が{NPICK}点そろっていません({len(p)}点)")
        if any(not re.fullmatch(r"[1-6]-[1-6]-[1-6]", x) for x in p):
            raise SystemExit(f"::error::{r['venue']}{r['no']}R の買い目の形が正しくありません")


def build_kekka(date, root):
    """前日の厳選5Rの答え合わせ。前日の分が作れなければ None(その場合、動画は答え合わせの部分を飛ばす)。
    買い目は、前日に展望で出したもの(tenbo/前日.json)そのまま。結果と払戻金は days/前日.json から。"""
    pd = prev_date(date)
    tp, dp = os.path.join(root, "tenbo", f"{pd}.json"), os.path.join(root, "days", f"{pd}.json")
    if not os.path.exists(tp):
        print(f"::warning title=前日の答え合わせを飛ばします::tenbo/{pd}.json がありません(前日の展望の記録)")
        return None
    if not os.path.exists(dp):
        print(f"::warning title=前日の答え合わせを飛ばします::days/{pd}.json がありません(前日の結果)")
        return None
    t, day = load_json(tp), load_json(dp)
    by = {(r["venue"], int(r["no"])): r for r in day.get("races", [])}
    rows, nres, nhit, pay = [], 0, 0, 0
    for r in sorted(t["races"], key=lambda x: -x["rank"]):          # 5位 → 1位の順
        x = by.get((r["venue"], int(r["no"])))
        if x is None:                                              # 結果が無いレース(中止・不具合・取得失敗)は、はずれにしない
            rows.append({"venue": r["venue"], "no": r["no"], "win": None, "pay": None, "verdict": "none"})
            continue
        nres += 1
        hit = x["win"] in r["picks"]
        nhit += hit
        pay += int(x["pay"]) if hit else 0
        rows.append({"venue": r["venue"], "no": r["no"], "win": x["win"], "pay": int(x["pay"]), "verdict": "hit" if hit else "miss"})
    if nres == 0:
        print("::warning title=前日の答え合わせを飛ばします::前日の厳選5Rの結果が1つも取れていません")
        return None
    rate = round(nhit * 100 / nres)
    recov = round(pay * 100 / (NPICK * 100 * nres))
    return {"date": pd, "rows": rows, "nres": nres, "nhit": nhit, "pay": pay, "rate": rate, "recov": recov}


def spoken(venue, no):
    return f"{venue}ボート、{no}レース"


def build_script(date, t, kekka, brand_reading):
    m, d = int(date[4:6]), int(date[6:])
    order = sorted(t["races"], key=lambda x: -x["rank"])          # 5位 → 1位(順位は言わない)
    beats = [{"type": "opening", "text": f"{m}月{d}日、ボートレース専門誌、{brand_reading}、厳選5レースの展望の時間です。"}]
    lsegs = ["本日は、" + spoken(order[0]["venue"], order[0]["no"]) + "。"]
    for r in order[1:-1]:
        lsegs.append(spoken(r["venue"], r["no"]) + "。")
    lsegs.append(spoken(order[-1]["venue"], order[-1]["no"]) + "の5レースです。")
    beats.append({"type": "list", "text": "".join(lsegs), "segs": lsegs})
    if kekka:
        n = kekka["nres"]
        s1 = "まずは、昨日の厳選5レースの結果です。"
        if kekka["nhit"] > 0:
            s2 = f"ツールの買い目は、{n}レース中{kekka['nhit']}レースで的中でした。的中率{kekka['rate']}パーセント、回収率は{kekka['recov']}パーセントでした。"
        else:
            s2 = "的中はありませんでした。"
        beats.append({"type": "kekka", "text": s1 + s2, "segs": [s1, s2]})
    for r in order:
        segs = [spoken(r["venue"], r["no"]) + "。買い目は、"] + [p.replace("-", "、") + "。" for p in r["picks"]]
        beats.append({"type": "tenbo", "race": r, "text": "".join(segs), "segs": segs})
    beats.append({"type": "ending", "text": f"発表してる買い目は、すべて直前情報を織り込む前の朝の時点のものです。直前情報を織り込んだ買い目は、ボートレース専門誌、{brand_reading}で公開していますので、動画概要欄のリンクから是非そちらをご覧ください。それでは、また明日、お会いしましょう。"})
    return beats


def assemble(beats, voice, last_tail=1.4):
    cursor, sr_ref, chunks = 0.0, None, []
    for i, b in enumerate(beats):
        voice.fast = (b["type"] == "tenbo")
        wav, q = voice.synth(b["text"])
        voice.fast = False
        a, sr = V.read_wav(wav)
        sr_ref = sr_ref or sr
        assert sr == sr_ref
        alen = len(a) / sr
        b["audioLen"] = round(alen, 3)
        b["audioOffset"] = V.LEAD
        b["visemes"], b["lipsync"] = V.pick_visemes(q, a, sr, alen, f'{i + 1}番目 {b["type"]}')
        tail = last_tail if i == len(beats) - 1 else V.TAIL
        b["dur"] = round(max(MIN_DUR[b["type"]], V.LEAD + alen + tail), 3)
        b["start"] = round(cursor, 3)
        chunks.append((cursor + V.LEAD, a))
        if "segs" in b:
            f = seg_fractions_fast(voice, b["segs"], b["type"] == "tenbo")   # 各文の開始位置(0〜1)
            voice.fast = False
            times = [round(V.LEAD + alen * x, 3) for x in f]
            if b["type"] == "tenbo":
                b["pickTimes"] = times[1:]                     # 先頭は「○○ボート、○レース。買い目は、」
            elif b["type"] == "list":
                b["listTimes"] = times
            elif b["type"] == "kekka":
                b["sumTime"] = times[1]
            del b["segs"]
        cursor += b["dur"]
    total = cursor
    master = np.zeros(int(total * sr_ref) + sr_ref, dtype=np.int16)
    for off, a in chunks:
        i0 = int(off * sr_ref)
        master[i0:i0 + len(a)] = a
    return total, master, sr_ref


def mmss(sec):
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"


def build_chapters(beats, total):
    ch = [["オープニング", 0]]
    for b in beats:
        if b["type"] == "kekka":
            ch.append(["昨日の結果", int(b["start"])])
        elif b["type"] == "tenbo":
            ch.append([f"{b['race']['venue']}{b['race']['no']}R", int(b["start"])])
        elif b["type"] == "ending":
            ch.append(["エンディング", int(b["start"])])
    end_t = int(total)
    while True:
        bad = None
        for i, (_, t) in enumerate(ch):
            nxt = ch[i + 1][1] if i + 1 < len(ch) else end_t
            if nxt - t < MIN_CHAPTER:
                bad = i
                break
        if bad is None or len(ch) <= 1:
            break
        if bad == 0:
            ch[0][0] = f"{ch[0][0]}・{ch[1][0]}"
            del ch[1]
        else:
            print(f"::warning::チャプター「{ch[bad][0]}」が10秒未満のため、外しました")
            del ch[bad]
    if len(ch) < 3:
        return []
    return [f"{mmss(t)} {n}" for n, t in ch]


def build_meta(date, t, kekka, beats, total, credit):
    m, d = int(date[4:6]), int(date[6:])
    title = f"{m}月{d}日の厳選5Rの展望"
    order = sorted(t["races"], key=lambda x: -x["rank"])
    names = "・".join(f"{r['venue']}ボート{r['no']}R" for r in order)
    lines = [f"{m}/{d}の厳選5レース({names})の買い目を、ボートレース解析ツール「BOAT REX PRO」の朝の時点の解析で発表します。", ""]
    ch = build_chapters(beats, total)
    if ch:
        lines += ["■チャプター"] + ch + [""]
    lines += ["■ご注意",
              "この動画の買い目は、直前情報を織り込む前の朝の時点のものです。直前情報を織り込んだ買い目は、下のWEBサイトで公開しています。",
              "買い目は、的中や収益を約束するものではありません。舟券の購入は、ご自身の判断でお願いします。", "",
              "■ボートレース専門誌 BOAT REX PRO",
              f"WEBサイト：{A.WEB_URL}",
              f"解析ツール: {A.SITE_URL}", "",
              "■クレジット", f"VOICEVOX:{credit}", "",
              "#ボートレース #競艇 #3連単"]
    tags = list(BASE_TAGS)
    for r in order:
        if r["venue"] not in tags:
            tags.append(r["venue"])
    return {"date": date, "title": title, "description": "\n".join(lines) + "\n", "tags": tags,
            "races": [{"rank": r["rank"], "venue": r["venue"], "no": r["no"]} for r in order]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="例 20261208(レースの日)")
    ap.add_argument("--voice", choices=["voicevox", "dummy"], default="voicevox")
    ap.add_argument("--voicevox-url", default="http://127.0.0.1:50021")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--brand", default="BOAT REX PRO")
    ap.add_argument("--brand-reading", default="ボートレックスプロ")
    ap.add_argument("--root", default=HERE)
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--stills", default="")
    ap.add_argument("--max-sec", type=float, default=0)
    ap.add_argument("--no-site", action="store_true", help="試験用: サイトのトップ画面を撮らない")
    args = ap.parse_args()

    date = args.date
    tp = os.path.join(args.root, "tenbo", f"{date}.json")
    if not os.path.exists(tp):
        print(f"::error title=展望の材料がありません::tenbo/{date}.json がありません")
        return 2
    t = load_json(tp)
    check_tenbo(t, date)
    os.makedirs(args.out, exist_ok=True)
    kekka = build_kekka(date, args.root)
    skip_note = os.path.join(args.out, "kekka_skipped.txt")
    if os.path.exists(skip_note):
        os.remove(skip_note)
    if kekka is None:       # 答え合わせを飛ばした日は、動画は上げるが、REXにメールで知らせる(workflowが、このファイルを見る)
        with open(skip_note, "w", encoding="utf-8") as f:
            f.write(f"{prev_date(date)}の厳選5Rの答え合わせ(動画の冒頭の表)を、飛ばして投稿します。前日の展望の記録か、前日の結果が取れていません。")
    m, d = int(date[4:6]), int(date[6:])
    print(f"[data] {date} 厳選5R: " + " / ".join(f"{r['rank']}位 {r['venue']}{r['no']}R" for r in t["races"]) +
          (f" / 前日の答え合わせ: {kekka['nhit']}/{kekka['nres']}的中・回収率{kekka['recov']}%" if kekka else " / 前日の答え合わせ: なし"))

    beats = build_script(date, t, kekka, args.brand_reading)
    voice = FastVoice(args.voice, args.voicevox_url, date=date)
    caster = voice.caster
    casters.write_used(args.out, caster, date)
    print(f"[caster] 今日のキャスター={caster['id']}(声: {caster['voice']})")
    total, master, sr = assemble(beats, voice)
    cnt = collections.Counter(b["lipsync"] for b in beats)
    print("[lipsync] " + " / ".join(f"{k} {v}か所" for k, v in cnt.items()))
    if set(cnt) != {"mora"} and args.voice == "voicevox":
        print(f"::warning title=口パクの方式を切り替えました::{dict(cnt)}")
    audio_path = os.path.join(args.out, "narration.wav")
    V.write_wav(audio_path, master, sr)

    order = sorted(t["races"], key=lambda x: -x["rank"])
    data = {
        "date": date, "dateLabel": f"{m}月{d}日", "brand": args.brand, "move1": "先マイ", "beats": beats,
        "bandLabel": BAND_LABEL, "credit": caster["credit"], "kekka": kekka,
        "names": [{"venue": r["venue"], "no": r["no"]} for r in order],
        "ticker": [f"{r['venue']}ボート <b>{r['no']}R</b>" for r in order],
        "nvenues": 0, "nraces": 5,
    }
    data["caster"] = casters.caster_json(caster)
    with open(os.path.join(HERE, "assets", "layout.json"), encoding="utf-8") as f:
        data["layout"] = json.load(f)
    with open(os.path.join(HERE, "tenbo_signboard.txt"), encoding="utf-8") as f:
        data["sign"] = [ln.strip() for ln in f if ln.strip()]
    shutil.copytree(os.path.join(HERE, "assets"), os.path.join(args.out, "assets"), dirs_exist_ok=True)
    casters.apply_assets(caster, os.path.join(args.out, "assets"))
    shot = None
    if not args.no_site:
        shot, _title = A.capture_site_top(os.path.join(args.out, "assets"))
    data["siteImg"] = "assets/site_top.png" if shot else ""
    with open(os.path.join(HERE, "tenbo_template.html"), encoding="utf-8") as f:
        html = f.read().replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False))
    html_path = os.path.join(args.out, "scene.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(args.out, "timeline.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    try:
        meta = build_meta(date, t, kekka, beats, total, caster["credit"])
        if len(meta["title"]) > 100:
            raise ValueError("タイトルが100文字を超えました")
        with open(os.path.join(args.out, "tenbo_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        with open(os.path.join(args.out, "description.txt"), "w", encoding="utf-8") as f:
            f.write(meta["description"])
    except Exception as e:
        print(f"::error::タイトル・概要欄を作れませんでした({type(e).__name__}: {e})。動画は作りますが、YouTubeへは投稿されません")
    print(f"[timeline] total {total:.1f}s ({total / 60:.2f}分)")
    for b in beats:
        print(f"   {b['type']:8s} start={b['start']:6.1f} dur={b['dur']:5.1f}" + (f"  {b['race']['venue']}{b['race']['no']}R" if b["type"] == "tenbo" else ""))

    stills = [float(x) for x in args.stills.split(",")] if args.stills else None
    out_mp4 = os.path.join(args.out, f"tenbo_{date}.mp4")
    height = int(round(args.width * 9 / 16))
    V.render(html_path, total, args.fps, args.width, height, out_mp4, audio_path,
             stills=stills, still_dir=os.path.join(args.out, "stills"), max_sec=args.max_sec or None)
    if not stills:
        print(f"[done] {out_mp4}  ({os.path.getsize(out_mp4) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
