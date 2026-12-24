#!/usr/bin/env python3
"""出走表サイト(https://boat-rex-pro.com/)の今日のトップ画面を撮って、固定の説明文といっしょに送る。
  Instagram … トップ画面(ページ全体)の画像を、自動で投稿する
  X         … 【本日の特選レース】の記事の先頭 +「続きは」+サイトのURL を、メールで送る(投稿はREXが手でする)。
              メールには、特選レースの出走表ページ(ページ全体)の画像を付ける(投稿に使う)
  python site_post.py --date 20261119 --out out                 → 今日の分を送る(同じ日は、Instagram・メールとも1回だけ)
  python site_post.py --date 20261119 --out out --force         → 送信済みでも、もう一度送る
  python site_post.py --date 20261118 --base https://boat-rex-pro.com/2026-11-18/ --out out --check
                                                                → 撮影と文の確認だけ(投稿もメールもしない)
今日の日付がトップ画面に出ていなければ(サイトの更新前)、何も送らずに赤で止まる(あとの時刻の回でやり直す)。
"""
import argparse, json, os, random, re, smtplib, sys, time, urllib.parse
from datetime import datetime, timezone, timedelta
from email.header import Header
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.parse import urljoin

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import x_post_mail as X          # noqa: E402  (文字数の数え方)
import instagram_reel as I       # noqa: E402  (Instagramへの投稿の部品)

SITE = "https://boat-rex-pro.com/"
IG_W, IG_H = 1080, 1350                      # Instagramの画像は、縦長が4:5まで。トップ画面は縦に長いので、ページ全体を縮めて、左右に余白を足して4:5にする

X_NG = ("買い目", "boat-rex", "BOAT REX", "http", "ご活用")      # これを含む文は、Xの投稿文に入れない(サイトに買い目は出していないため)
X_LIMIT = 280                                                  # 無料アカウントの上限(日本語は1文字=2、URLは23)


def x_body(article, room):
    """記事の先頭から、文の区切りで、room(Xの数え方)に入るところまでを返す。入れる文が無ければ空文字"""
    sents = [t.strip() for t in re.findall(r"[^。!?!?\n]+[。!?!?]*", article or "")]
    sents = [t for t in sents if t and not any(w.lower() in t.lower() for w in X_NG)]
    body = ""
    for t in sents:
        if X.x_weight(body + t) > room:
            break
        body += t
    if body or not sents:
        return body
    cut = sents[0]                       # 最初の1文だけで長すぎるときは、「、」で切る。無ければ文字で切る
    while cut and X.x_weight(cut + "…") > room:
        cut = cut[:-1]
    k = cut.rfind("、")
    return (cut[:k] if k >= len(cut) // 2 else cut) + "…"


def x_text(date, venue, no, article):
    """Xの投稿文(特選レースの記事の先頭 +「続きは」+サイトのURL)。
    URLの後ろに日付の印(?d=日付)を付けて、毎日別のURLにする(Xが前の日のカードを覚えていても、関係なくなる)"""
    url = SITE + f"?d={date}"
    head = f"【本日の特選レース】{venue}{no}R\n"
    tags = "\n#ボートレース #競艇\n"
    body = x_body(article, X_LIMIT - 23 - X.x_weight(head + tags + "続きは👇\n"))
    if body:
        return head + body + tags + "続きは👇\n" + url
    return head + tags.lstrip("\n") + "出走表はこちら👇\n" + url


def x_len(text, date):
    return X.x_weight(text.replace(SITE + f"?d={date}", "")) + 23


IG_TEXT = ("BOAT REX PRO オリジナル出走表(無料・毎朝更新)\n"
           "開催している全場を、場ごとの新聞にしました。公式の成績データから、過去1年の実績を独自に計算しています。\n\n"
           "・勝率ランク(SSS/SS/S)と平均STランク\n"
           "・モーター気配(5段階の矢印)と、節間成績・節間平均ST\n"
           "・艇番別の全国/当地の勝率・2連率・3連率\n"
           "・1号艇の逃げ率・差され率・まくられ率\n"
           "・場の特徴、コース別1着率、決まり手ランキング\n"
           "・前日の展示タイムTOP10、3連単の出目ランキング\n"
           "\n"
           + SITE + "\n"
           "的中・収益を保証するものではありません。\n"
           "#ボートレース #競艇 #出走表")


class NotReady(RuntimeError):
    """サイトの更新前など、「今は無理だが、あとの回でできる」状態"""


def og_image_ok(ctx, url, date):
    """Xのカードに出す画像(og:image)が、今日の分として公開されているか。(True/False, 理由)"""
    if f"og_{date}" not in url:
        return False, f"og:image が今日の画像ではありません({url})"
    try:
        r = ctx.request.get(url, timeout=30000)
        if r.status != 200:
            return False, f"og:image の画像がまだ公開されていません(応答 {r.status}: {url})"
        if "image" not in (r.headers.get("content-type") or "") or len(r.body()) < 5000:
            return False, f"og:image の中身が画像ではありません({url})"
        return True, "リンク用の画像あり"
    except Exception as e:
        return False, f"og:image の確認に失敗しました({type(e).__name__}: {e})"


def capture(base, out_dir, date, check_images=True, log=print):
    """トップ画面(Instagram用)と、選ばれたレースの出走表ページ(Xのメール用)を撮る。失敗したら例外"""
    from playwright.sync_api import sync_playwright
    from PIL import Image
    os.makedirs(out_dir, exist_ok=True)
    base = base.rstrip("/") + "/"
    mm, dd = int(date[4:6]), int(date[6:8])
    res = {}
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--font-render-hinting=none"])

        def newpage(w):
            ctx = br.new_context(viewport={"width": w, "height": 1000}, device_scale_factor=1, locale="ja-JP", timezone_id="Asia/Tokyo")
            pg = ctx.new_page()
            pg.route("**/api/hit*", lambda r: r.fulfill(status=200, content_type="application/json", body='{"ok":true}'))   # 訪問者カウンターを増やさない
            pg.route("**/*cloudflareinsights.com/**", lambda r: r.abort())
            return pg

        # ---- トップ画面 ----
        pg = newpage(1200)
        pg.goto(base, wait_until="load", timeout=60000)
        pg.wait_for_function("document.fonts.ready.then(()=>true)")
        top_txt = pg.inner_text("body")
        if f"{mm}月{dd}日" not in top_txt:
            raise NotReady(f"今日({mm}月{dd}日)の出走表ではありません(トップ画面に日付がありません)。サイトの更新前かもしれません")
        if check_images:
            ok = False
            for _ in range(20):          # 画像の読み込みを、最長20秒待つ
                bad = pg.evaluate("[...document.images].filter(i=>!(i.complete&&i.naturalWidth>0)).map(i=>i.src)")
                if not bad:
                    ok = True
                    break
                pg.wait_for_timeout(1000)
            if not ok:
                raise NotReady("トップ画面の画像が表示されません: " + " / ".join(bad[:3]))
        pg.wait_for_timeout(800)
        og_url = pg.evaluate("(document.querySelector('meta[property=\"og:image\"]')||{}).content||''")
        if not og_url:
            res["og"] = (False, "サイトのトップに、リンク用の画像の設定(og:image)がまだありません。サイトの更新が、この機能の前の版のままかもしれません")
        else:
            res["og"] = og_image_ok(pg.context, og_url, date)
        # ---- 特選レース(トップの【本日の特選レース】の、場・レース・記事) ----
        tk = pg.evaluate("""(()=>{const el=document.querySelector('.tsn'); if(!el) return null;
            const a=el.querySelector('a.tsk'), p=el.querySelector('.tsp');
            return (a&&p)?{href:a.getAttribute('href'), label:a.textContent.trim(), text:p.innerText.trim()}:null})()""")
        if not tk:
            raise RuntimeError("トップ画面に【本日の特選レース】がありません(.tsn が読めません)")
        m = re.match(r"(.+?)ボート(\d{1,2})R", tk["label"])
        if not m:
            raise RuntimeError(f"特選レースの場とレース番号が読めません({tk['label']})")
        venue, no = m.group(1), int(m.group(2))
        try:                              # 運営者が /admin で書き換えた文章があれば、そちらを使う(サイトの表示と同じ)
            resp = pg.context.request.get(urljoin(base, f"/api/tokusen?d={date}"), timeout=20000)
            own = (resp.json().get("text") or "").strip() if resp.status == 200 else ""
        except Exception as e:
            log(f"[特選レース] 書き換えた文章は確認できませんでした({type(e).__name__})。画面の文章を使います")
            own = ""
        res["article"] = own or tk["text"]
        if not res["article"]:
            raise RuntimeError("特選レースの記事が空です")
        raw = os.path.join(out_dir, "_top_full.png")
        pg.screenshot(path=raw, full_page=True)                       # ページ全体(上から下まで)
        im = Image.open(raw).convert("RGB")
        bg = im.getpixel((2, 2))                                      # 余白の色は、ページの背景と同じにする
        sc = min(IG_W / im.width, IG_H / im.height)                   # 全体が4:5の枠に入る大きさ
        small = im.resize((max(1, round(im.width * sc)), max(1, round(im.height * sc))), Image.LANCZOS)
        canvas = Image.new("RGB", (IG_W, IG_H), bg)
        canvas.paste(small, ((IG_W - small.width) // 2, (IG_H - small.height) // 2))
        top = os.path.join(out_dir, f"site_top_{date}.jpg")
        canvas.save(top, "JPEG", quality=92)
        res["top"] = top
        log(f"[トップ] ページ全体 {im.width}x{im.height} → 画像 {IG_W}x{IG_H}(縮尺 {sc:.2f}) / 特選レース: {venue}{no}R")
        pg.context.close()

        # ---- 特選レースの出走表ページ ----
        pg = newpage(1782)
        pg.goto(urljoin(base, tk["href"]), wait_until="load", timeout=60000)
        pg.wait_for_function("document.fonts.ready.then(()=>true)"); pg.wait_for_timeout(1200)
        n = no
        if not pg.evaluate("(n)=>!!document.querySelector('#rc'+n)", n):
            raise RuntimeError(f"{venue}{n}Rの出走表がありません(#rc{n})")
        pg.evaluate("(n)=>{location.hash='#r'+n}", n); pg.wait_for_timeout(700)
        if pg.evaluate("(n)=>getComputedStyle(document.querySelector('#rc'+n)).display", n) == "none":
            raise RuntimeError(f"{n}Rの出走表が表示されません")
        title = pg.inner_text(f"#rc{n} .rt").replace("← スワイプ", "").strip()
        rp = os.path.join(out_dir, f"_race_{date}.png")
        H2 = int(pg.evaluate("document.documentElement.scrollHeight")) + 40      # ページ全体が画面に入る高さにして、出走表の箱の座標で切り出す
        W2 = max(1782, int(pg.evaluate("document.documentElement.scrollWidth")))      # 横に長いページは、右が切れない幅にする
        pg.set_viewport_size({"width": W2, "height": min(H2, 6000)}); pg.wait_for_timeout(500)
        pg.evaluate("window.scrollTo(0,0)"); pg.wait_for_timeout(200)
        box = pg.evaluate("""(n)=>{const b=document.querySelector('#rc'+n).getBoundingClientRect(); return {width:b.width,height:b.height}}""", n)
        if box["width"] < 600 or box["height"] < 200:
            raise RuntimeError(f"{n}Rの出走表の大きさが想定と違います({box['width']:.0f}x{box['height']:.0f})")
        pg.screenshot(path=rp, timeout=90000)                        # ページ全体が入る画面の大きさにして撮る(full_page は、ページによって終わらないことがある)
        race = os.path.join(out_dir, f"race_{date}.jpg")
        Image.open(rp).convert("RGB").save(race, "JPEG", quality=90)
        res["race"] = race
        res["info"] = {"venue": venue, "no": n, "title": title}
        log(f"[出走表] {venue} {n}R({title}) / {os.path.getsize(race) / 1e6:.1f}MB")
        br.close()
    return res


def publish_site_image(token, uid, url, caption):
    """画像の投稿(サイトの画面なので、「AIで作った」の申告は付けない)"""
    res = I.api("POST", f"{uid}/media", {"image_url": url, "caption": caption}, token)
    cid = res["id"]
    print(f"[ig] 投稿の準備を始めました(番号 {cid})")
    for _ in range(30):
        st = I.api("GET", cid, {"fields": "status_code,status"}, token)
        code = st.get("status_code", "")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise I.ApiError(f"Instagramが画像を受け付けませんでした: {st}")
        time.sleep(10)
    else:
        raise I.ApiError("5分待っても処理が終わりませんでした")
    pub = I.api("POST", f"{uid}/media_publish", {"creation_id": cid}, token)
    mid = pub["id"]
    link = ""
    try:
        link = I.api("GET", mid, {"fields": "permalink"}, token).get("permalink", "")
    except I.ApiError:
        pass
    return mid, link


def send_mail(date, text, race_jpg, info):
    user = os.environ.get("MAIL_USER", "").strip()
    to = os.environ.get("MAIL_TO", "").strip() or user
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not pw:
        raise RuntimeError("GMAIL_APP_PASSWORD(または MAIL_USER)が登録されていないため、メールを送れません")
    m, d = int(date[4:6]), int(date[6:8])
    wt = x_len(text, date)
    intent = "https://x.com/intent/tweet?text=" + urllib.parse.quote(text, safe="")
    subject = f"【X投稿】{m}/{d} 出走表サイトの紹介(画像つき)"
    cap = f"{info['venue']}{info['no']}R" + (f"({info['grade']})" if info.get("grade") else "")
    plain = ("1. このメールの画像「{cap}の出走表」を保存します。\n2. 下のリンクを押すと、文章が入った状態でXの投稿画面が開きます。\n3. 保存した画像を付けて、投稿します。\n"
             .replace("{cap}", cap) +
             ""
             "開かないとき・文字が崩れるときは、下の「投稿文」をコピーして、Xに貼り付けてください。\n"
             f"\n▼Xの投稿画面を開く\n{intent}\n\n▼投稿文(コピー用)\n{text}\n")
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    html = (f"<p>1. このメールの画像「{cap}の出走表」を保存します。<br>2. 下のリンクを押すと、文章が入った状態でXの投稿画面が開きます。<br>3. 保存した画像を付けて、投稿します。<br>"
            "開かないとき・文字が崩れるときは、下の「投稿文」をコピーして、Xに貼り付けてください。</p>"
            f"<p><a href=\"{intent}\" style=\"font-size:20px;font-weight:bold\">▶ Xの投稿画面を開く</a></p>"
            f"<p>▼投稿文(コピー用)</p><p style=\"white-space:pre-wrap;border:1px solid #ccc;padding:10px\">{esc(text)}</p>")
    msg = MIMEMultipart("mixed")
    msg["Subject"] = Header(subject, "utf-8"); msg["From"] = user; msg["To"] = to
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain, "plain", "utf-8")); alt.attach(MIMEText(html, "html", "utf-8"))
    msg.attach(alt)
    with open(race_jpg, "rb") as f:
        img = MIMEImage(f.read(), _subtype="jpeg")
    img.add_header("Content-Disposition", "attachment", filename=("utf-8", "", f"{cap}_出走表_{date}.jpg"))
    msg.attach(img)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
            s.login(user, pw)
            s.sendmail(user, [to], msg.as_string())
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError("Gmailにログインできませんでした。GMAIL_APP_PASSWORD(16桁のアプリパスワード)が正しいか、2段階認証がオンか確認してください")
    return to, subject, wt


def record(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    jst = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M JST")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(data, at=jst), f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--base", default=SITE)
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--check", action="store_true", help="撮影と文の確認だけ(投稿もメールもしない)")
    ap.add_argument("--final", action="store_true", help="その日の最後の回。まだ送れていなければ、赤で終わる")
    ap.add_argument("--skip-image-check", action="store_true", help="試験用: 画像の読み込み確認を飛ばす")
    a = ap.parse_args()
    date = a.date or datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")
    rec_ig = os.path.join(HERE, "uploaded", f"{date}_site_ig.json")
    rec_mail = os.path.join(HERE, "uploaded", f"{date}_site_mail.json")
    need_ig = a.force or not os.path.exists(rec_ig)
    need_mail = a.force or not os.path.exists(rec_mail)
    if not a.check and not need_ig and not need_mail:
        print(f"::notice::{date} は、Instagramもメールも送信済みです。何もしません(もう一度送るときは force にチェックを入れてください)")
        return 0
    print(f"[文字数] Instagram {len(IG_TEXT)} / 2200")

    def waiting(msg):
        """「いまは無理で、あとの回ならできる」とき。最後の回なら赤、そうでなければ、送らずに終わる(黄色の注意)"""
        if a.final:
            print(f"::error title=今日の分を送れませんでした::{msg}。今日の最後の確認でも、準備ができていません")
            return 1
        print(f"::notice::{msg}。送らずに、次の確認まで待ちます")
        return 0

    try:
        r = capture(a.base, a.out, date, check_images=not a.skip_image_check)
    except NotReady as e:
        return waiting(str(e))
    except Exception as e:
        print(f"::error title=サイトの画面を撮れませんでした::{e}")
        return 1
    og_ok, og_why = r.get("og", (False, "og の確認が行われませんでした"))
    print(f"[リンク用の画像] {'OK' if og_ok else 'まだ'}: {og_why}")
    info = r["info"]
    text_x = x_text(date, info["venue"], info["no"], r["article"])
    print(f"---- Xの投稿文({x_len(text_x, date)} / {X_LIMIT}) ----\n{text_x}\n--------")
    if a.check:
        print("[確認のみ] 投稿もメールもしません。画像は out に保存しました")
        return 0
    rc = 0
    pending = ""
    # ---- Instagram(サイトの画面が撮れていれば、すぐ投稿する) ----
    if need_ig:
        try:
            token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
            if not token:
                raise I.ApiError("GitHubのシークレット IG_ACCESS_TOKEN がありません")
            uid, name = I.find_account(token)
            url = I.host_file(r["top"], "site-tmp", f"site_{date}.jpg", date)
            mid, link = publish_site_image(token, uid, url, IG_TEXT)
            record(rec_ig, {"mediaId": mid, "permalink": link})
            print(f"[ig] 投稿しました: {link or mid}")
        except Exception as e:
            print(f"::error title=Instagramに投稿できませんでした::{e}")
            rc = 1
    # ---- Xのメール(Xのカードに出す画像が、サイトに公開されてから送る) ----
    if need_mail:
        if not og_ok:
            pending = f"Xのメールは、まだ送れません: {og_why}"
        else:
            try:
                to, subject, wt = send_mail(date, text_x, r["race"], r["info"])
                record(rec_mail, {"to": to, "subject": subject, "race": r["info"]})
                print(f"[mail] 送りました: {to}  件名={subject}")
            except Exception as e:
                print(f"::error title=メールを送れませんでした::{e}")
                rc = 1
    if pending:
        return max(rc, waiting(pending))
    return rc


if __name__ == "__main__":
    sys.exit(main())
