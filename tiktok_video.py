# -*- coding: utf-8 -*-
"""TikTok用の縦動画(声なし): ロゴがズームイン → 中央に【運営者の独り言】の原文がタイプライター式で出る。BGMつき。
使い方: python tiktok_video.py --date YYYYMMDD [--out out_tiktok]"""
import argparse, html, json, os, re, subprocess, urllib.request
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

import tiktok_bgm

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = "https://boat-rex-pro.com"
W, H, FPS = 1080, 1920, 30
INTRO, TAIL = 1.4, 3.0
CPS = 7.0                                       # 1秒に出す文字数
SENT_GAP, PAGE_HOLD = 0.4, 1.6                  # 文の間の休みと、ページが変わる前に止める時間
LOGO_W, LOGO_Y = 720, 230                       # ロゴの横幅と、上からの位置
TX, TW, TH = 90, 900, 900              # 字幕の場所
  # キャスターの大きさと、右・下の余白
FONT_SIZE, LINE_H = 48, 76
MAX_MB = 16.5                                   # メールに付けられる大きさ(Gmailは25MBまで。添付すると約1.37倍になる)
FONTS = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "BOAT-REX-PRO-build/1.0", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def read_article(date, site=SITE):
    """サイトのトップに今出ている独り言。/admin で書き換えた文があれば、そちら"""
    page = get(site + f"/?d={date}")
    m = re.search(r'<div class="sec colm" data-d="(\d{8})"([^>]*)>(.*?)</p>', page, re.S)
    if not m:
        raise SystemExit("::error::サイトに【運営者の独り言】がありません")
    if m.group(1) != date:
        raise SystemExit(f"::error::サイトの独り言は {m.group(1)} の分で、今日({date})の分ではありません")
    own = ""
    try:
        own = (json.loads(get(site + f"/api/column?d={date}")).get("text") or "").strip()
    except Exception as e:
        print(f"::warning::書き換えた文章を確認できませんでした({type(e).__name__})。サイトの画面の文章を使います")
    if own:
        return own
    p = re.search(r'<p class="colp"[^>]*>(.*)', m.group(3), re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", p.group(1)))).strip() if p else ""
    if not text or "hidden" in m.group(2):
        raise SystemExit("::error::今日の独り言の文章が空です")
    return text


def sentences(text):
    """[(原文の1文, 段落の終わりか)]。長すぎる文は「、」で分ける"""
    out = []
    for para in re.split(r"\n+", text.replace("\r", "")):
        parts = [p for p in re.findall(r"[^。!?!?]+[。!?!?」』)]*", para.strip()) if p.strip()]
        for p in parts:
            while len(p) > 120 and "、" in p[30:120]:
                k = p.rindex("、", 30, 120) + 1
                out.append([p[:k], False]); p = p[k:]
            out.append([p, False])
        if parts:
            out[-1][1] = True
    return out


def wrap(text, font, width):
    lines, cur = [], ""
    for ch in text:
        if cur and font.getlength(cur + ch) > width and ch not in "、。」』)!?!?ぁぃぅぇぉっゃゅょー":
            lines.append(cur); cur = ch
        else:
            cur += ch
    return lines + [cur] if cur else lines


def layout(sents, font):
    """字幕のページ分け。戻り値: 文ごとに (ページ番号, その文より前の行, この文の行)"""
    max_lines, page, used, out = TH // LINE_H, 0, [], []
    for text, end in sents:
        lines = wrap(text, font, TW)
        if used and len(used) + len(lines) > max_lines:
            page, used = page + 1, []
        out.append((page, list(used), lines[:max_lines]))
        used += lines
        if end and used and len(used) < max_lines:
            used.append("")
    return out


def load_logo():
    im = Image.open(os.path.join(HERE, "tiktok_logo.png")).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
    im = im.crop((box[0] - 20, box[1] - 20, box[2] + 20, box[3] + 20))
    bg = im.getpixel((2, 2))
    if bg != (255, 255, 255):                    # 地の色がわずかに白でないときは、白にそろえる(四角い枠が見えないように)
        a = np.array(im); a[(a > 244).all(axis=2)] = 255; im = Image.fromarray(a)
    return im.resize((LOGO_W, round(im.height * LOGO_W / im.width)), Image.LANCZOS)


def encode(frames, wav_path, out, extra):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", wav_path, "-c:v", "libx264", "-preset", "medium", *extra, "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-shortest", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in frames():
        p.stdin.write(f)
    p.stdin.close()
    if p.wait() != 0:
        raise SystemExit("::error::動画を作れませんでした(ffmpeg)")


def timeline(pages):
    """文ごとの (出し始める秒, 出し終わるまでの秒) と、動画の長さ"""
    t, items = INTRO, []
    for i, (page, _before, lines) in enumerate(pages):
        dur = sum(map(len, lines)) / CPS
        items.append((t, dur))
        last_of_page = i + 1 == len(pages) or pages[i + 1][0] != page
        t += dur + (PAGE_HOLD if last_of_page else SENT_GAP)
    return items, t + TAIL


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True); ap.add_argument("--out", default="out_tiktok")
    ap.add_argument("--site", default=SITE)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    article = read_article(a.date, a.site)
    font = ImageFont.truetype(next(f for f in FONTS if os.path.exists(f)), FONT_SIZE)
    pages = layout(sentences(article), font)
    heights = {p: before + lines for p, before, lines in pages}     # ページごとの全部の行
    items, total = timeline(pages)
    wav_path = os.path.join(a.out, "bgm.wav")
    tiktok_bgm.write(wav_path, total)
    logo = load_logo()

    def frames():
        idx, last_key, last = -1, None, b""
        for n in range(int(total * FPS)):
            now = n / FPS
            while idx + 1 < len(items) and now >= items[idx + 1][0]:
                idx += 1
            count = 0
            if idx >= 0:
                start, dur = items[idx]
                count = int(sum(map(len, pages[idx][2])) * min(1.0, (now - start) / (dur or 1)))
            z = min(1.0, now / 1.0)
            z = 1 - (1 - z) ** 3
            key = (idx, count, round(z, 3))
            if key != last_key:
                img = Image.new("RGB", (W, H), (255, 255, 255))
                s = 0.15 + 0.85 * z
                lg = logo if z >= 1 else logo.resize((max(1, int(logo.width * s)), max(1, int(logo.height * s))), Image.BILINEAR)
                img.paste(lg, ((W - lg.width) // 2, LOGO_Y + (logo.height - lg.height) // 2))
                if idx >= 0:
                    d = ImageDraw.Draw(img)
                    page, before, lines = pages[idx]
                    y0 = 960 - len(heights[page]) * LINE_H // 2     # そのページの文章が、画面の中央に来る位置
                    for row, line in enumerate(before):
                        d.text((TX, y0 + row * LINE_H), line, font=font, fill=(20, 20, 20))
                    left = count
                    for row, line in enumerate(lines, len(before)):
                        d.text((TX, y0 + row * LINE_H), line[:left], font=font, fill=(20, 20, 20))
                        left = max(0, left - len(line))
                last_key, last = key, img.tobytes()
            yield last

    out = os.path.join(a.out, f"tiktok_{a.date}.mp4")
    encode(frames, wav_path, out, ["-crf", "23"])
    if os.path.getsize(out) > MAX_MB * 1024 * 1024:
        rate = max(int(MAX_MB * 0.92 * 8 * 1024 / total) - 96, 100)
        encode(frames, wav_path, out, ["-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k"])
    size = os.path.getsize(out) / 1024 / 1024
    if size > 18:
        raise SystemExit(f"::error::動画が大きすぎてメールに付けられません({size:.1f}MB / {total:.0f}秒)")
    json.dump({"seconds": round(total), "article": article}, open(os.path.join(a.out, "info.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[動画] {out} {total:.1f}秒 {size:.1f}MB / {len(article)}文字")


if __name__ == "__main__":
    main()
