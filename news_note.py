# -*- coding: utf-8 -*-
"""
news_note.py ― noteに貼る「特選レース」の買い目(直前情報を読み込む前・1コース先マイ・5つの帯)の画像と文面を作り、メールで送る。

・特選レースは、出走表サイト(https://boat-rex-pro.com/)のトップに出ている「イン逃げ鉄板⁇TOP5」の1位。順位は計算し直さず、サイトの表示を読み取る。
・サイトの日付が出走表の日付になるまで待つ(最長20分)。ならないとき・1位が読めないときは、送らずに失敗で終える。
・買い目は、出走表サイトと同じ計算(非公開側の news_picks.py)。1位の買い目が計算できないときは、2位に替えず、送らずに失敗で終える。
・出走表は、非公開側の data/race_card_latest.json を使う。今日の出走表でないときは、古い買い目を送らない。
・画像(PNG)1枚を、ZIPにせず、そのままメールに添付する。
・メールは、Xのメールと同じ仕組み(Gmail・アプリパスワード)。同じ日の二重送信は、uploaded/日付_note_mail.json で防ぐ。

環境変数: MAIL_USER, MAIL_TO, GMAIL_APP_PASSWORD
使い方: python news_note.py --bsp bsp --out note_out [--force] [--no-mail]
"""
import argparse
import glob
import json
import os
import re
import smtplib
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from PIL import Image, ImageDraw, ImageFont

JST = timezone(timedelta(hours=9))

VENUE_CODE = {"桐生": "01", "戸田": "02", "江戸川": "03", "平和島": "04", "多摩川": "05", "浜名湖": "06",
              "蒲郡": "07", "常滑": "08", "津": "09", "三国": "10", "びわこ": "11", "住之江": "12",
              "尼崎": "13", "鳴門": "14", "丸亀": "15", "児島": "16", "宮島": "17", "徳山": "18",
              "下関": "19", "若松": "20", "芦屋": "21", "福岡": "22", "唐津": "23", "大村": "24"}
NAME = {v: k for k, v in VENUE_CODE.items()}

# 帯の並びと名前(news_picks.py と同じ。非公開側の news_picks.py が読めるときは、そちらを使う)
BANDS = ["prob", "bal", "ev", "hm", "ml"]
LABELS = {"prob": ("確率(高)", "確率1〜8位"), "bal": ("確率(中)", "確率7〜18位"), "ev": ("確率(低)", "確率17〜36位"),
          "hm": ("確率(高)〜(中)", "確率1〜18位"), "ml": ("確率(中)〜(低)", "確率19〜36位")}

# 艇の色(出走表サイトと同じ): 1白 2黒 3赤 4青 5黄 6緑 → (背景, 文字, 枠)
BOAT = {1: ("#ffffff", "#111111", "#8a8a8a"), 2: ("#111111", "#ffffff", None), 3: ("#d62828", "#ffffff", None),
        4: ("#1d6fd1", "#ffffff", None), 5: ("#f4d81c", "#111111", None), 6: ("#1e9e3a", "#ffffff", None)}

# 画像の寸法(note の本文では、幅620px前後に縮小して表示される。その2倍で作って、拡大しても読める細かさにする)
W = 1200
MARGIN = 32
LABEL_W = 232
CELL = 38
DASH = 10
CHIP_GAP = 14
CHIP_W = CELL * 3 + DASH * 2
LINE_H = CELL + 10
SITE = "https://boat-rex-pro.com/"
WAIT_TRIES, WAIT_SEC = 21, 60      # サイトの反映を待つ回数と間隔(最長20分)

TEMPLATE = (
    "前日に、解析ツール BOAT REX PRO を使用し、攻め筋を1コース先マイを選択した際の買い目です。\n"
    "ボートレース(競艇)専門誌 BOAT REX PRO(https://boat-rex-pro.com/)では、\n"
    "直前情報を読み込んだ上での買い目を掲載しています。\n"
    "また、ボートレース(競艇)専門誌 BOAT REX PROでは、買い目だけでなく、\n"
    "予想に役立つオリジナル出走表を掲載しています。ぜひご活用ください。"
)


def log(s):
    print(s, flush=True)


def find_font(bold=True):
    names = ["NotoSansCJK-Bold.ttc", "NotoSansCJK-Medium.ttc", "NotoSansCJK-Regular.ttc"] if bold else \
            ["NotoSansCJK-Regular.ttc", "NotoSansCJK-Medium.ttc"]
    for n in names:
        for p in glob.glob(f"/usr/share/fonts/**/{n}", recursive=True):
            return p
    for p in glob.glob("/usr/share/fonts/**/*CJK*", recursive=True) + glob.glob("/usr/share/fonts/**/*Gothic*", recursive=True):
        return p
    raise RuntimeError("日本語のフォント(fonts-noto-cjk)が見つかりません")


class Fonts:
    def __init__(self):
        self.bold_path = find_font(True)
        self.reg_path = find_font(False)
        self._c = {}

    def get(self, size, bold=True):
        k = (size, bold)
        if k not in self._c:
            self._c[k] = ImageFont.truetype(self.bold_path if bold else self.reg_path, size)
        return self._c[k]


def text_w(d, s, font):
    return d.textlength(s, font=font)


def draw_chip(d, x, y, key, fonts):
    """3つの艇番を、色つきの四角で並べる(例 1-4-3)。幅 CHIP_W"""
    nums = [int(n) for n in key.split("-")]
    f = fonts.get(28, True)
    for i, n in enumerate(nums):
        cx = x + i * (CELL + DASH)
        bg, fg, bd = BOAT[n]
        d.rounded_rectangle([cx, y, cx + CELL - 1, y + CELL - 1], radius=7, fill=bg, outline=bd, width=2 if bd else 0)
        tw = text_w(d, str(n), f)
        d.text((cx + (CELL - tw) / 2, y + CELL / 2), str(n), font=f, fill=fg, anchor="lm")
        if i < 2:
            d.rectangle([cx + CELL + 1, y + CELL // 2 - 1, cx + CELL + DASH - 2, y + CELL // 2 + 1], fill="#8a94a3")


def chips_per_line():
    area = W - MARGIN * 2 - LABEL_W
    return max(1, int((area + CHIP_GAP) // (CHIP_W + CHIP_GAP)))


def band_lines(n):
    per = chips_per_line()
    return max(1, -(-n // per))


def race_height(pk):
    h = 56 + 14
    if pk and pk.get("ok"):
        for b in BANDS:
            h += band_lines(len(pk["bands"][b])) * LINE_H + 22
    else:
        h += 80
    return h + 22


def render_image(path, date, venue, race_nos, picks, fonts):
    """picks: {race_no: {ok, bands:{帯:[{key,prob}|key]}}}"""
    HEAD, FOOT = 168, 96
    total = HEAD + sum(race_height(picks.get(n)) for n in race_nos) + FOOT
    img = Image.new("RGB", (W, total), "#ffffff")
    d = ImageDraw.Draw(img)
    # 上の帯
    d.rectangle([0, 0, W, HEAD], fill="#0f2742")
    d.text((MARGIN, 40), "解析ツール BOAT REX PRO", font=fonts.get(32), fill="#ffd54a", anchor="lm")
    title = f"{date.month}月{date.day}日 特選レース {venue} {race_nos[0]}R の買い目"
    size = 52
    while size > 30 and text_w(d, title, fonts.get(size)) > W - MARGIN * 2:      # 横幅に収まる大きさにする(途中で改行しない)
        size -= 2
    d.text((MARGIN, 94), title, font=fonts.get(size), fill="#ffffff", anchor="lm")
    d.text((MARGIN, 144), "直前情報を読み込む前 ・ 攻め筋は1コース先マイ", font=fonts.get(26, False), fill="#c9d6e8", anchor="lm")
    y = HEAD + 8
    per = chips_per_line()
    for n in race_nos:
        pk = picks.get(n)
        d.rectangle([MARGIN, y, W - MARGIN, y + 56], fill="#1f3a5f")
        d.text((MARGIN + 18, y + 28), f"{venue} {n}R", font=fonts.get(34), fill="#ffffff", anchor="lm")
        y += 56 + 14
        if pk and pk.get("ok"):
            for i, band in enumerate(BANDS):
                items = pk["bands"][band]
                keys = [c["key"] if isinstance(c, dict) else c for c in items]
                lines = band_lines(len(keys))
                rh = lines * LINE_H + 22
                d.rectangle([MARGIN, y, W - MARGIN, y + rh - 1], fill="#f4f7fb" if i % 2 == 0 else "#ffffff")
                lab, rg = LABELS[band]
                d.text((MARGIN + 14, y + 22), lab, font=fonts.get(27), fill="#16273d", anchor="lm")
                d.text((MARGIN + 14, y + 56), f"{rg}", font=fonts.get(21, False), fill="#4a5a70", anchor="lm")
                d.text((MARGIN + 14, y + 84), f"{len(keys)}点", font=fonts.get(23), fill="#b3261e", anchor="lm")
                for j, k in enumerate(keys):
                    cx = MARGIN + LABEL_W + (j % per) * (CHIP_W + CHIP_GAP)
                    cy = y + 11 + (j // per) * LINE_H
                    draw_chip(d, cx, cy, k, fonts)
                y += rh
        else:
            d.rectangle([MARGIN, y, W - MARGIN, y + 79], fill="#f1f1f1")
            d.text((MARGIN + 18, y + 40), "このレースは、計算できませんでした", font=fonts.get(28), fill="#6b6b6b", anchor="lm")
            y += 80
        y += 22
    # 下の帯
    d.rectangle([0, total - FOOT, W, total], fill="#0f2742")
    d.text((W / 2, total - FOOT + 34), "直前情報を読み込んだ買い目・オリジナル出走表は、こちら", font=fonts.get(26), fill="#ffffff", anchor="mm")
    d.text((W / 2, total - FOOT + 70), "https://boat-rex-pro.com/", font=fonts.get(30), fill="#ffd54a", anchor="mm")
    # 色数を減らして、ファイルを軽くする(べた塗りの絵なので、見た目はほぼ変わらない。メールで送れる大きさに収めるため)
    img = img.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    img.save(path, "PNG", optimize=True)
    return total


def load_cards(bsp):
    p = os.path.join(bsp, "data", "race_card_latest.json")
    d = json.load(open(p, encoding="utf-8"))
    ds = sorted(d.keys())[-1]
    return ds, d[ds]


def compute_picks(bsp, ds, races):
    sys.path.insert(0, os.path.abspath(bsp))
    import news_picks      # 非公開側の部品(出走表サイトと同じ計算)
    global BANDS, LABELS
    BANDS, LABELS = list(news_picks.BANDS), dict(news_picks.LABELS)
    out = {}
    for r in news_picks.compute(races, ds, repo_dir=bsp):
        out[(r["venue"], r["race_no"])] = r
    return out


class NotReady(Exception):
    pass


def parse_top1(html, date):
    """サイトのトップのHTML → (場名, レース番号)。今日の版でない・1位が読めないときは NotReady"""
    if f'<span class="vd">{date.month}月{date.day}日版</span>' not in html:
        raise NotReady(f"サイトが、まだ{date.month}月{date.day}日版になっていません")
    for block in html.split('<div class="tk">')[1:]:
        head = re.sub(r"<[^>]+>", "", block.split("</h3>")[0])
        if not head.startswith("イン逃げ鉄板"):
            continue
        m = re.search(r'<span class="rk[^"]*">1</span><span class="w">([^<]+?)ボート(\d{1,2})R</span>', block)
        if m and m.group(1) in VENUE_CODE:
            return m.group(1), int(m.group(2))
        break
    raise NotReady("サイトの「イン逃げ鉄板⁇TOP5」の1位が読めません")


def fetch_site():
    url = f"{SITE}?note={int(time.time())}"      # 使い回しの古い画面を避ける
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; BoatRexNote/1.0)",
                                               "Cache-Control": "no-cache", "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def wait_top1(date, fetch=fetch_site, tries=WAIT_TRIES, sec=WAIT_SEC):
    last = ""
    for i in range(tries):
        try:
            return parse_top1(fetch(), date)
        except Exception as e:      # 通信の失敗も、待ってやり直す
            last = str(e) if isinstance(e, NotReady) else f"サイトを開けません({type(e).__name__}: {e})"
        log(f"[待ち {i + 1}/{tries}] {last}")
        if i + 1 < tries:
            time.sleep(sec)
    raise NotReady(last)


def build_mail(date, title):
    return (
        f"■ タイトル欄\nボートレース(競艇)専門誌\n\n"
        f"■ 見出し\n{title}\n\n"
        f"■ 本文(定型)\n{TEMPLATE}\n\n"
        f"■ ハッシュタグ\n#競艇#ボートレース#専門誌#予想#買い目\n\n"
        f"■ 画像\n添付の画像1枚を保存して、noteの本文で「+」→「画像」を押して選んでください。\n"
    )


def send_mail(user, to, pw, subject, body, image_paths):
    msg = MIMEMultipart("mixed")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = user
    msg["To"] = to
    msg.attach(MIMEText(body, "plain", "utf-8"))
    for ip in image_paths:      # 画像(PNG)を、ZIPにせず、1枚ずつそのまま付ける
        with open(ip, "rb") as f:
            part = MIMEImage(f.read(), _subtype="png")
        part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", os.path.basename(ip)))
        msg.attach(part)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=120) as s:
        s.login(user, pw)
        s.sendmail(user, [to], msg.as_string())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bsp", default="bsp", help="非公開側(boat-scenario-pro)を取り出したフォルダ")
    ap.add_argument("--out", default="note_out")
    ap.add_argument("--force", action="store_true", help="送信済みでも・日付が今日でなくても、作って送る")
    ap.add_argument("--no-mail", action="store_true", help="メールを送らない(画像と文面だけ作る)")
    ap.add_argument("--picks-json", default="", help="試験用: 計算の代わりに、この買い目のファイルを使う")
    ap.add_argument("--per-image", type=int, default=0, help="使いません(note-mail.yml の指定を受け付けるためだけ)")
    ap.add_argument("--site-html", default="", help="試験用: サイトを開く代わりに、このHTMLを使う")
    a = ap.parse_args()

    ds, day = load_cards(a.bsp)
    today = datetime.now(JST).strftime("%Y%m%d")
    if ds != today and not a.force:
        log(f"::error::出走表のデータが今日のものではありません(データの日付 {ds} / 今日 {today})。古い買い目は送りません")
        return 1
    date = datetime.strptime(ds, "%Y%m%d").date()
    rec = os.path.join("uploaded", f"{ds}_note_mail.json")
    if os.path.exists(rec) and not a.force and not a.no_mail:
        log(f"[skip] {ds} は送信済みです({rec})")
        return 0

    try:
        if a.site_html:
            venue, rno = parse_top1(open(a.site_html, encoding="utf-8").read(), date)
        else:
            venue, rno = wait_top1(date)
    except NotReady as e:
        log(f"::error::{e}。メールは送りません")
        return 1
    log(f"特選レース(サイトのイン逃げ鉄板⁇の1位): {venue} {rno}R({ds})")
    if str(rno) not in day.get(VENUE_CODE[venue], {}):
        log(f"::error::出走表のデータに {venue} {rno}R がありません。メールは送りません")
        return 1

    races = [{"venue": venue, "race_no": rno}]
    if a.picks_json:
        raw = json.load(open(a.picks_json, encoding="utf-8"))
        picks = {(k.split("|")[0], int(k.split("|")[1])): v for k, v in raw.items()}
    else:
        picks = compute_picks(a.bsp, ds, races)
    pk = picks.get((venue, rno), {})
    if not pk.get("ok"):
        log(f"::error::{venue} {rno}R の買い目を計算できませんでした({pk.get('reason', '')})。メールは送りません")
        return 1

    os.makedirs(a.out, exist_ok=True)
    for f in glob.glob(os.path.join(a.out, "*")):
        os.remove(f)
    p = os.path.join(a.out, f"{date.month}月{date.day}日_特選レース_{venue}{rno}R.png")
    h = render_image(p, date, venue, [rno], {rno: pk}, Fonts())
    files = [p]
    log(f"  画像 {os.path.basename(p)}  高さ {h}px  {os.path.getsize(p) // 1024}KB")

    title = f"{date.month}月{date.day}日 特選レース {venue} {rno}R の買い目"
    body = build_mail(date, title)
    with open(os.path.join(a.out, "mail_body.txt"), "w", encoding="utf-8") as f:
        f.write(f"件名: {title}\n\n{body}")
    if a.no_mail:
        log("[no-mail] メールは送りません")
        return 0

    user = os.environ.get("MAIL_USER", "").strip()
    to = os.environ.get("MAIL_TO", "").strip() or user
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not pw:
        log("::error::GMAIL_APP_PASSWORD(または MAIL_USER)が登録されていないため、メールを送れません")
        return 1
    try:
        send_mail(user, to, pw, title, body, files)
    except smtplib.SMTPAuthenticationError:
        log("::error::Gmailにログインできませんでした。GMAIL_APP_PASSWORD が正しいか確認してください")
        return 1
    except Exception as e:
        log(f"::error::メールを送れませんでした: {type(e).__name__}: {e}")
        return 1
    os.makedirs("uploaded", exist_ok=True)
    jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    with open(rec, "w", encoding="utf-8") as f:
        json.dump({"to": to, "subject": title, "images": len(files), "venue": venue, "race_no": rno, "at": jst}, f, ensure_ascii=False, indent=1)
    log(f"[mail] 送りました: {to}  件名={title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
