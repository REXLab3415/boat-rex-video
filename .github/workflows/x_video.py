# -*- coding: utf-8 -*-
"""X用の動画(本日の特選レースの出走表の画像 + 記事のテロップ)を作って、メールで送る。投稿はREXが手でする。
使い方: python x_video.py --date YYYYMMDD [--final]"""
import argparse, json, os, re, smtplib, sys, urllib.parse
from email.message import EmailMessage
from urllib.parse import urljoin
from PIL import Image, ImageDraw, ImageFont

import tiktok_bgm
import tiktok_video as V                       # 文の区切り・折り返し・動画の書き出しの部品を使う

SITE = "https://boat-rex-pro.com/"
USER = "sg34153415@gmail.com"
W, H, FPS = 1080, 1350, 30
INTRO, TAIL = 1.5, 3.0
CPS = 7.0                                      # 1秒に出す文字数(長い日は速くする)
MAX_SEC = 136                                  # Xの無料アカウントは140秒まで
TABLE_Y, TABLE_MAX_H = 210, 620
TEXT_X, TEXT_W, FONT_SIZE, LINE_H = 60, 960, 42, 64


class NotReady(RuntimeError):
    pass


def capture(date, out):
    """(場, レース番号, 記事, 出走表の画像のパス)"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--font-render-hinting=none"])
        ctx = br.new_context(viewport={"width": 1782, "height": 1400}, locale="ja-JP", timezone_id="Asia/Tokyo")
        pg = ctx.new_page()
        pg.route("**/api/hit*", lambda r: r.fulfill(status=200, content_type="application/json", body='{"ok":true}'))   # 訪問者を数えない
        pg.route("**/*cloudflareinsights.com/**", lambda r: r.abort())
        pg.goto(SITE + f"?d={date}", wait_until="load", timeout=60000)
        pg.wait_for_timeout(2500)
        tk = pg.evaluate("""(()=>{const el=document.querySelector('.tsn[data-d]'); if(!el) return null;
            const a=el.querySelector('a.tsk'), t=el.querySelector('.tsp');
            return (a&&t)?{d:el.dataset.d, href:a.getAttribute('href'), label:a.textContent.trim(), text:t.innerText.trim()}:null})()""")
        if not tk or tk["d"] != date:
            raise NotReady("今日の【本日の特選レース】が、まだサイトに出ていません")
        m = re.match(r"(.+?)ボート\s*(\d{1,2})R", tk["label"])
        if not m:
            raise RuntimeError(f"特選レースの場とレース番号が読めません({tk['label']})")
        venue, no = m.group(1), int(m.group(2))
        try:                                   # /admin で書き換えた文章があれば、そちら
            r = ctx.request.get(urljoin(SITE, f"/api/tokusen?d={date}"), timeout=20000)
            own = (r.json().get("text") or "").strip() if r.status == 200 else ""
        except Exception:
            own = ""
        article = own or tk["text"]
        if not article:
            raise NotReady("特選レースの記事が空です")
        pg.goto(urljoin(SITE, tk["href"]), wait_until="load", timeout=60000)
        pg.wait_for_timeout(1500)
        pg.evaluate("(n)=>{location.hash='#r'+n}", no)
        pg.wait_for_timeout(900)
        el = pg.locator(f"#rc{no}")
        if not el.count() or not el.is_visible():
            raise RuntimeError(f"{venue}{no}Rの出走表が表示されません")
        pg.evaluate("(n)=>document.querySelectorAll('#rc'+n+' .rt *').forEach(e=>{if(e.textContent.includes('スワイプ')&&!e.children.length)e.textContent=''})", no)
        path = os.path.join(out, "table.png")
        el.screenshot(path=path, timeout=90000)
        br.close()
    return venue, no, article, path


def build(date, venue, no, article, table_path, out):
    font_path = next(f for f in V.FONTS if os.path.exists(f))
    font, head = ImageFont.truetype(font_path, FONT_SIZE), ImageFont.truetype(font_path, 52)
    tbl = Image.open(table_path).convert("RGB")
    s = min((W - 20) / tbl.width, TABLE_MAX_H / tbl.height)
    tbl = tbl.resize((round(tbl.width * s), round(tbl.height * s)), Image.LANCZOS)
    text_y = TABLE_Y + tbl.height + 40
    V.W, V.H, V.TW, V.LINE_H, V.TH = W, H, TEXT_W, LINE_H, H - text_y - 30
    pages = V.layout(V.sentences(article), font)
    chars = [sum(map(len, lines)) for _, _, lines in pages]
    turns = [i + 1 == len(pages) or pages[i + 1][0] != pages[i][0] for i in range(len(pages))]
    holds = sum(V.PAGE_HOLD if t else V.SENT_GAP for t in turns)
    room = MAX_SEC - INTRO - TAIL - holds
    if room <= 0:
        raise RuntimeError("記事が長すぎて、140秒に収まりません")
    cps = max(CPS, sum(chars) / room)
    t, items = INTRO, []
    for n, turn in zip(chars, turns):
        items.append((t, n / cps))
        t += n / cps + (V.PAGE_HOLD if turn else V.SENT_GAP)
    total = t + TAIL

    base = Image.new("RGB", (W, H), (255, 255, 255))
    logo = V.load_logo()
    logo = logo.resize((520, round(logo.height * 520 / logo.width)), Image.LANCZOS)
    base.paste(logo, ((W - logo.width) // 2, 10))
    d = ImageDraw.Draw(base)
    title = f"【本日の特選レース】{venue}{no}R"
    d.text(((W - head.getlength(title)) // 2, TABLE_Y - 75), title, font=head, fill=(200, 20, 20))
    base.paste(tbl, ((W - tbl.width) // 2, TABLE_Y))

    def frames():
        idx, last_key, last = -1, None, b""
        for f in range(int(total * FPS)):
            now = f / FPS
            while idx + 1 < len(items) and now >= items[idx + 1][0]:
                idx += 1
            count = 0
            if idx >= 0:
                start, dur = items[idx]
                count = int(chars[idx] * min(1.0, (now - start) / (dur or 1)))
            if (idx, count) != last_key:
                img = base.copy()
                if idx >= 0:
                    dr = ImageDraw.Draw(img)
                    _, before, lines = pages[idx]
                    for row, line in enumerate(before):
                        dr.text((TEXT_X, text_y + row * LINE_H), line, font=font, fill=(20, 20, 20))
                    left = count
                    for row, line in enumerate(lines, len(before)):
                        dr.text((TEXT_X, text_y + row * LINE_H), line[:left], font=font, fill=(20, 20, 20))
                        left = max(0, left - len(line))
                last_key, last = (idx, count), img.tobytes()
            yield last

    wav = os.path.join(out, "bgm.wav")
    tiktok_bgm.write(wav, total)
    mp4 = os.path.join(out, f"x_{date}.mp4")
    V.encode(frames, wav, mp4, ["-crf", "23"])
    if os.path.getsize(mp4) > 16.5 * 1024 * 1024:
        rate = max(int(15 * 8 * 1024 / total) - 96, 100)
        V.encode(frames, wav, mp4, ["-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k"])
    print(f"[動画] {total:.1f}秒 {os.path.getsize(mp4) / 1e6:.1f}MB / {len(article)}文字")
    return mp4, round(total)


def send(date, venue, no, mp4, sec):
    text = f"【本日の特選レース】{venue}{no}R\n出走表と見どころは動画で👇\n#ボートレース #競艇\n{SITE}"
    intent = "https://x.com/intent/tweet?text=" + urllib.parse.quote(text, safe="")
    body = ("1. 添付の動画を保存\n2. 下のリンクを押して、Xの投稿画面を開く\n3. 保存した動画を付けて「ポストする」\n\n"
            f"▼Xの投稿画面を開く\n{intent}\n\n▼投稿文\n{text}\n\n動画の長さ: {sec}秒\n")
    m = EmailMessage()
    m["Subject"] = f"【X動画投稿】{int(date[4:6])}/{int(date[6:])} 特選レース {venue}{no}R"
    m["From"] = m["To"] = USER
    m.set_content(body)
    with open(mp4, "rb") as f:
        m.add_attachment(f.read(), maintype="video", subtype="mp4", filename=f"x_{date}.mp4")
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=180) as s:
        s.login(USER, pw)
        s.send_message(m)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    out = "out_x"
    os.makedirs(out, exist_ok=True)
    try:
        venue, no, article, table = capture(a.date, out)
    except NotReady as e:
        print(f"::{'error' if a.final else 'notice'}::{e}")
        return 1 if a.final else 0
    mp4, sec = build(a.date, venue, no, article, table, out)
    send(a.date, venue, no, mp4, sec)
    os.makedirs("uploaded", exist_ok=True)
    with open(f"uploaded/{a.date}_xvideo.json", "w", encoding="utf-8") as f:
        json.dump({"race": f"{venue}{no}R", "seconds": sec}, f, ensure_ascii=False)
    print("送りました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
