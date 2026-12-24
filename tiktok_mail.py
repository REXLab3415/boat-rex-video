# -*- coding: utf-8 -*-
"""TikTok用の動画を1本ずつメールで送る(投稿はREXが手でする)。使い方: python tiktok_mail.py --date YYYYMMDD"""
import argparse, glob, json, os, smtplib, sys
from email.message import EmailMessage
import casters

URL = "https://www.tiktok.com/tiktokstudio/upload"
TAGS = "#ボートレース #競艇 #BOATREXPRO"
VIDEOS = [("tool", "ツールの使い方", "out_tool/tool_short_{d}.mp4", "0", "BOAT REX PRO 解析ツールの使い方"),
          ("news", "サイトの紹介", "out_news/news_short_{d}.mp4", "2", "解析ツール付きの出走表サイト BOAT REX PRO")]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--date", required=True); d = ap.parse_args().date
    user = "sg34153415@gmail.com"
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    rec = f"uploaded/{d}_tiktok.json"
    sent = json.load(open(rec, encoding="utf-8")) if os.path.exists(rec) else []
    missing = []
    for key, name, path, shift, head in VIDEOS:
        if key in sent:
            continue
        path = path.format(d=d)
        if not os.path.exists(path):
            missing.append(name); continue
        os.environ["CASTER_SHIFT"] = shift
        c = casters.pick_for_date(d)
        cap = f"{head}\n※20歳未満は舟券を買えません。\nVOICEVOX:{c.get('credit') or c['voice']}\n{TAGS}".replace("VOICEVOX:VOICEVOX:", "VOICEVOX:")
        m = EmailMessage()
        m["Subject"] = f"【TikTok投稿】{int(d[4:6])}/{int(d[6:])} {name}"
        m["From"] = m["To"] = user
        m.set_content(f"1. 添付の動画を保存\n2. 投稿の画面を開いて、動画をドラッグ\n{URL}\n3. 下の投稿文を貼って「投稿」\n\n----- 投稿文 -----\n{cap}\n")
        with open(path, "rb") as f:
            m.add_attachment(f.read(), maintype="video", subtype="mp4", filename=f"tiktok_{key}_{d}.mp4")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=180) as s:
            s.login(user, pw); s.send_message(m)
        sent.append(key)
        os.makedirs("uploaded", exist_ok=True)
        json.dump(sent, open(rec, "w", encoding="utf-8"))
        print(f"送りました: {name}")
    if missing:
        print(f"::error::動画が作れなかったため、送れていません: {'・'.join(missing)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
