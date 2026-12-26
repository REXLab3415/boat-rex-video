# -*- coding: utf-8 -*-
"""TikTok動画の「声に渡す文」を作る。字幕は原文のまま出すので、ここの直しは声にだけ効く。
読み間違いが見つかったら、下の WORDS に「("書き方", "ヨミ"),」を1行足す。
選手名は、公式の選手名簿(ファン手帳・期別成績)のカナを使う。"""
import json, os, re, subprocess, tempfile, unicodedata, urllib.request

FAN_URL = "https://www.boatrace.jp/static_extra/pc_static/download/data/kibetsu/fan{}.lzh"
WORDS = [("出足", "デアシ"), ("行き足", "イキアシ"), ("回り足", "マワリアシ"), ("伸び足", "ノビアシ"),
         ("足色", "アシイロ"), ("機力", "キリョク"), ("節一", "セツイチ"), ("他艇", "タテイ"),
         ("逃げ率", "ニゲリツ"), ("差し率", "サシリツ"), ("優出", "ユウシュツ"), ("後付け", "アトヅケ")]
DIGIT = "ゼロ イチ ニー サン ヨン ゴー ロク ナナ ハチ キュー".split()
GRADE = {"1": "ワン", "I": "ワン", "2": "ツー", "II": "ツー", "3": "スリー", "III": "スリー"}


def small(k):
    """名簿が小さい字(ョ・ュ)を大きい字で持っているときの直し(ショウ・リョウ・ジュン など、まちがえにくい形だけ)"""
    k = re.sub(r"([キシチニヒミリギジビピ])ヨ(?=ウ)", r"\1ョ", k)
    k = re.sub(r"([シジ])ユ", r"\1ュ", k)
    return re.sub(r"([キチニヒミリギビピ])ユ(?=ウ)", r"\1ュ", k)


def parse_fan(data):
    """固定長(CP932)の名簿 → {名字+名前: [名字, ヨミ(全部), ヨミ(名字)]}"""
    out = {}
    for line in data.split(b"\n"):
        if len(line) < 35 or not line[:4].isdigit():
            continue
        name = line[4:20].decode("cp932", "ignore").replace("\u3000", " ").split()
        kana = unicodedata.normalize("NFKC", line[20:35].decode("cp932", "ignore")).split()
        kana = [small(k) for k in kana]
        if name and kana:
            out["".join(name)] = [name[0] if len(name) > 1 else "", "".join(kana), kana[0] if len(kana) > 1 else ""]
    return out


def download_names(year):
    """新しい期から順に取りに行く。取れなければ例外"""
    yy = year % 100
    last = None
    for code in (f"{yy:02d}10", f"{yy:02d}04", f"{yy - 1:02d}10"):
        try:
            req = urllib.request.Request(FAN_URL.format(code), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "fan.lzh")
                open(p, "wb").write(raw)
                body = subprocess.run(["lha", "pq", p], capture_output=True, check=True).stdout
            names = parse_fan(body)
            if len(names) > 1000:
                print(f"[名簿] fan{code} から {len(names)}人")
                return names
            last = f"fan{code}: {len(names)}人しか読めません"
        except Exception as e:
            last = f"fan{code}: {type(e).__name__}: {e}"
        print("[名簿]", last)
    raise RuntimeError(last)


def load_names(year, cache="uploaded/racer_kana.json"):
    """戻り値: (名簿, 警告文)。取れないときは前に保存した名簿を使う"""
    try:
        names = download_names(year)
        os.makedirs(os.path.dirname(cache) or ".", exist_ok=True)
        json.dump(names, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
        return names, ""
    except Exception as e:
        if os.path.exists(cache):
            return json.load(open(cache, encoding="utf-8")), "今日は選手名簿を取れなかったため、前に保存した名簿を使いました。"
        return {}, f"選手名簿を取れなかったため、選手名を読み間違えているかもしれません({e})。"


def _comma(m):
    return m.group(1) + "、コンマ、" + DIGIT[int(m.group(2))] + DIGIT[int(m.group(3))]


def convert(article, names):
    """記事全体 → 声に渡す文。改行と「。」の位置は変えない。戻り値: (文の一覧に使う置き換え関数, 読めないかもしれない選手)"""
    plain = re.sub(r"[ \u3000]", "", article)
    found = sorted((n for n in names if n in plain), key=len, reverse=True)
    surnames = {}
    for n in found:
        s, _, k = names[n]
        if s and k:
            surnames[s] = k
    unknown = []
    for s in dict.fromkeys(re.findall(r"([一-龥々ヶノ]{1,5})選手", plain)):
        if s in names or s in surnames or any(s.endswith(n) for n in found):
            continue
        ks = {v[2] for v in names.values() if v[0] == s and v[2]}
        if len(ks) == 1:
            surnames[s] = ks.pop()
        elif ks or not any(s.endswith(x) for x in surnames):
            unknown.append(s)

    def fix(t):
        t = unicodedata.normalize("NFKC", t)
        t = re.sub(r"\(\s*[↑↓↗↘→←⇒⇧⇩]+\s*\)", "", t)
        t = re.sub(r"[↑↓↗↘←⇧⇩]", "", t).replace("→", "、").replace("⇒", "、")
        for n in found:
            s, full, _ = names[n]
            key = unicodedata.normalize("NFKC", n)
            pat = r"[ ]*".join(map(re.escape, key))
            t = re.sub(pat, full, t)
        for s in sorted(surnames, key=len, reverse=True):
            t = re.sub(re.escape(unicodedata.normalize("NFKC", s)) + r"(?=選手|さん)", surnames[s], t)
        t = re.sub(r"(?<![A-Za-z])PG(?:I|1)(?![I0-9A-Za-z])", "ピージーワン", t)
        t = re.sub(r"(?<![A-Za-z])SG(?![A-Za-z])", "エスジー", t)
        t = re.sub(r"(?<![A-Za-z])G(III|II|I|[123])(?![I0-9A-Za-z])", lambda m: "ジー" + GRADE[m.group(1)], t)
        t = re.sub(r"(?<![A-Za-z])ST(?![A-Za-z])", "スタート", t)
        t = re.sub(r"(スタート(?:は|が|も)?)\s*(?:コンマ|0?\.)\s*(\d)(\d)(?!\d)", _comma, t)
        t = re.sub(r"コンマ\s*(\d)(\d)(?!\d)", lambda m: "コンマ、" + DIGIT[int(m.group(1))] + DIGIT[int(m.group(2))], t)
        t = re.sub(r"(?<![\d.])([1-6])[.・]([1-6])着", r"\1、\2着", t)
        t = re.sub(r"(?<![0-9一二三四五六七八九何数])十分(?![間後前])", "じゅうぶん", t)
        for k, v in WORDS:
            t = t.replace(k, v)
        return t.lstrip("、")

    return fix, unknown
