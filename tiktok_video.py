# -*- coding: utf-8 -*-
"""TikTok用の縦動画: ロゴがズームイン → 中央にタイプライター式の字幕(記事の原文) → 右下のキャスターが【運営者の独り言】を読む。
使い方: python tiktok_video.py --date YYYYMMDD [--voice voicevox|dummy] [--out out_tiktok]"""
import argparse, html, io, json, os, random, re, subprocess, sys, urllib.request, wave
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

import casters
import tiktok_yomi as Y
from build_video import Voice, read_wav, pick_visemes

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = "https://boat-rex-pro.com"
W, H, FPS = 1080, 1920, 30
INTRO, GAP, TAIL = 1.4, 0.25, 1.0
LOGO_W, LOGO_Y = 720, 230                       # ロゴの横幅と、上からの位置
TX, TW, TH = 90, 900, 760               # 字幕の場所
CAST_W, CAST_RIGHT, CAST_BOTTOM = 480, 60, 0   # キャスターの大きさと、右・下の余白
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


def load_caster(c):
    d = casters.asset_dir(c)
    meta = casters.caster_json(c)
    base = Image.open(os.path.join(d, "caster_base.png")).convert("RGBA")
    part = {k: Image.open(os.path.join(d, k + ".png")).convert("RGBA") for k in meta["patches"]}
    out = {}
    for mouth in ("closed", "a", "i", "u", "e", "o"):
        for blink in (False, True):
            im = base.copy()
            for name in ["mouth_" + mouth] + (["eyes_closed"] if blink else []):
                p = meta["patches"][name]
                im.alpha_composite(part[name], (p["x"], p["y"]))
            out[(mouth, blink)] = im.resize((CAST_W, round(im.height * CAST_W / im.width)), Image.LANCZOS)
    return out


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True); ap.add_argument("--voice", default="voicevox")
    ap.add_argument("--url", default="http://127.0.0.1:50021"); ap.add_argument("--out", default="out_tiktok")
    ap.add_argument("--site", default=SITE)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    article = read_article(a.date, a.site)
    names, warn = Y.load_names(int(a.date[:4]))
    fix, unknown = Y.convert(article, names)
    voice = Voice(a.voice, a.url, date=a.date)
    sents = sentences(article)

    sr, pcm, items, t = None, [], [], INTRO
    heard = []
    for text, _end in sents:
        spoken = fix(text)
        wav, q = voice.synth(spoken)
        x, rate = read_wav(wav); sr = sr or rate
        dur = len(x) / sr
        vis, _ = pick_visemes(q, x, sr, dur, text[:10])
        items.append((t, dur, vis))
        heard.append(re.sub(r"['_/]", "", q.get("kana") or spoken))      # アクセントの記号は外す
        pcm.append((t, x)); t += dur + GAP
    total = t + TAIL
    track = np.zeros(int(total * sr) + 1, dtype=np.int16)
    for start, x in pcm:
        i = int(start * sr); track[i:i + len(x)] = x[:len(track) - i]
    wav_path = os.path.join(a.out, "voice.wav")
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(track.tobytes())

    font = ImageFont.truetype(next(f for f in FONTS if os.path.exists(f)), FONT_SIZE)
    pages = layout(sents, font)
    heights = {p: before + lines for p, before, lines in pages}     # ページごとの全部の行(後の文が上書き=最後の形)
    logo = load_logo()
    cast = load_caster(voice.caster)
    ch = cast[("closed", False)].height
    cpos = (W - CAST_W - CAST_RIGHT, H - CAST_BOTTOM - ch)

    def frames():
        rnd = random.Random(int(a.date))
        blink_at, idx, last_key, last = rnd.uniform(2, 4), -1, None, b""
        for n in range(int(total * FPS)):
            now = n / FPS
            while idx + 1 < len(items) and now >= items[idx + 1][0]:
                idx += 1
            mouth, count = "closed", 0
            if idx >= 0:
                start, dur, vis = items[idx]
                rel = now - start
                mouth = next((s for b, e, s in vis if b <= rel < e), "closed")
                count = int(sum(map(len, pages[idx][2])) * min(1.0, rel / (dur * 0.9 or 1)))
            blink = blink_at <= now < blink_at + 0.13
            if now >= blink_at + 0.13:
                blink_at = now + rnd.uniform(2.5, 5)
            z = min(1.0, now / 1.0)
            z = 1 - (1 - z) ** 3
            key = (idx, count, mouth, blink, round(z, 3))
            if key != last_key:
                img = Image.new("RGB", (W, H), (255, 255, 255))
                s = 0.15 + 0.85 * z
                lg = logo if z >= 1 else logo.resize((max(1, int(logo.width * s)), max(1, int(logo.height * s))), Image.BILINEAR)
                img.paste(lg, ((W - lg.width) // 2, LOGO_Y + (logo.height - lg.height) // 2))
                if idx >= 0:
                    d = ImageDraw.Draw(img)
                    _, before, lines = pages[idx]
                    left = count
                    total_lines = len(heights[pages[idx][0]])
                    y0 = 900 - total_lines * LINE_H // 2        # そのページの文章が、画面の中央に来る位置
                    for row, line in enumerate(before):
                        d.text((TX, y0 + row * LINE_H), line, font=font, fill=(20, 20, 20))
                    for row, line in enumerate(lines, len(before)):
                        d.text((TX, y0 + row * LINE_H), line[:left], font=font, fill=(20, 20, 20))
                        left = max(0, left - len(line))
                c = cast[(mouth if mouth in ("a", "i", "u", "e", "o") else "closed", blink)]
                img.paste(c, cpos, c)
                last_key, last = key, img.tobytes()
            yield last

    out = os.path.join(a.out, f"tiktok_{a.date}.mp4")
    encode(frames, wav_path, out, ["-crf", "23"])
    if os.path.getsize(out) > MAX_MB * 1024 * 1024:
        rate = int(MAX_MB * 0.92 * 8 * 1024 / total) - 96
        encode(frames, wav_path, out, ["-b:v", f"{max(rate, 100)}k", "-maxrate", f"{max(rate, 100)}k", "-bufsize", f"{max(rate, 100) * 2}k"])
    size = os.path.getsize(out) / 1024 / 1024
    if size > 18:
        raise SystemExit(f"::error::動画が大きすぎてメールに付けられません({size:.1f}MB / {total:.0f}秒)")
    c = voice.caster
    notes = [warn] if warn else []
    if unknown:
        notes.append("読み方を確認できなかった名前: " + "・".join(unknown))
    json.dump({"credit": c.get("credit") or c["voice"], "seconds": round(total), "heard": heard, "notes": notes},
              open(os.path.join(a.out, "info.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[動画] {out} {total:.1f}秒 {size:.1f}MB")


if __name__ == "__main__":
    main()
