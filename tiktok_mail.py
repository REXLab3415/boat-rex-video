# -*- coding: utf-8 -*-
"""TikTok用の動画をメールで送る(投稿はREXが手でする)。使い方: python tiktok_mail.py --date YYYYMMDD"""
import argparse, json, os, smtplib, sys
from email.message import EmailMessage

URL = "https://www.tiktok.com/tiktokstudio/upload"
TAGS = "#ボートレース #競艇 #BOATREXPRO"
USER = "sg34153415@gmail.com"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--date", required=True); d = ap.parse_args().date
    info = json.load(open("out_tiktok/info.json", encoding="utf-8"))
    cap = f"VOICEVOX:{info['credit']}\n{TAGS}".replace("VOICEVOX:VOICEVOX:", "VOICEVOX:")
    body = (f"1. 添付の動画を保存\n2. 投稿の画面を開いて、動画をドラッグ\n{URL}\n3. 下の投稿文を貼って「投稿」\n\n"
            f"----- 投稿文 -----\n{cap}\n------------------\n\n動画の長さ: {info['seconds']}秒\n")
    if info["notes"]:
        body += "\n【注意】\n" + "\n".join(info["notes"]) + "\n"
    body += "\n----- 声が読んだカナ(読み間違いの確認用) -----\n" + "\n".join(info["heard"]) + "\n"
    m = EmailMessage()
    m["Subject"] = f"【TikTok投稿】{int(d[4:6])}/{int(d[6:])} 運営者の独り言"
    m["From"] = m["To"] = USER
    m.set_content(body)
    with open(f"out_tiktok/tiktok_{d}.mp4", "rb") as f:
        m.add_attachment(f.read(), maintype="video", subtype="mp4", filename=f"tiktok_{d}.mp4")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=180) as s:
        s.login(USER, os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")); s.send_message(m)
    os.makedirs("uploaded", exist_ok=True)
    json.dump(["column"], open(f"uploaded/{d}_tiktok.json", "w", encoding="utf-8"))
    print("送りました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
