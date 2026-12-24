# -*- coding: utf-8 -*-
"""
見張り: 「更新・投稿が、止まったまま終わる」ことを無くす。
途中の経過は見ない。「結果(投稿の記録・成功した実行)があるか」だけを、30分おきに見て、足りなければ、その項目を起こし直す。

見る項目(日本時間。D=前日、T=今日):
  1. 答え合わせ動画(D)     0:10〜19:00  uploaded/D.json が無い → 全レース検証(allrace-run-public.yml)を、日付つきで起動
                                          (保存済みなら公式に触らず、動画の材料を置いて、動画づくりを起動する。保存が無ければ、取り直す)
  2. 出走表サイトの更新(T)   7:10〜19:00  6:50以降に成功した毎日の更新(daily-public.yml)が無い → 起動
  1b. 答え合わせショート(D)  0:40〜19:00  動画(D)はあるのに uploaded/D_short.json が無い → short.yml を起動
  3. Instagram(D)           6:10〜20:00  uploaded/D_ig.json か D_ig_thumb.json が無い → instagram-reel.yml を post で起動
  4. Xの投稿文メール(D)      6:10〜12:00  uploaded/D_mail.json が無い(動画の公開から10分以上) → x-mail.yml を起動
  5. 出走表サイトの紹介(T)   10:10〜19:00 uploaded/T_site_ig.json か T_site_mail.json が無い → site-post.yml を起動
  6. 紹介ショート(T)        12:10〜19:00 uploaded/T_newsshort.json が無い → news-short.yml を起動
  7. ツール紹介ショート(T)   15:10〜19:30 uploaded/T_toolshort.json が無い → tool-short.yml を起動
  9. 買い目の画像メール(T)   7:10〜19:00  uploaded/T_note_mail.json が無い → note-mail.yml を起動(毎日の更新のあとの自動の回が、動かなかったときの保険)
  8. 厳選5Rの展望(T)        3:15〜8:00   uploaded/T_tenbo.json が無い(今日の毎日の更新は成功している) → tenbo.yml を起動(tenbo_enabled.txt が on のときだけ)

二重起動の防止: 動いている・順番待ち・直近20分以内に起動した実行があれば、起動しない。投稿記録がある項目は、何もしない。
やり直しの上限: 失敗が12回(動画は、成功を挟まずに連続12回。時間切れで続きへ進んだ回は、失敗に数えない。起こし直す間隔は、失敗が重なるほど20→40→80→120分と広げて、12回が1日に散らばるようにする)に達した項目は、起動を止めて、メールで知らせる。
メール: 日本時間 7時台・12時台・19時台の最初の回に、まだ終わっていない主な項目を、1通にまとめて送る(Xのメールは含めない)。
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
REPO = os.environ.get("GITHUB_REPOSITORY", "REXLab3415/boat-rex-video")
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
RECENT_MIN = 20


class Env:
    """GitHubとファイルを触る部分(試験では、これを差し替える)"""

    def __init__(self, now=None):
        self.now = now or datetime.now(JST)
        self._runs = {}

    def rec(self, name):
        p = os.path.join("uploaded", name + ".json")
        if not os.path.exists(p):
            return None
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def runs(self, wf):
        if wf in self._runs:
            return self._runs[wf]
        out = subprocess.run(
            ["gh", "run", "list", "--repo", REPO, "--workflow", wf, "--limit", "60",
             "--json", "status,conclusion,createdAt,event"],
            capture_output=True, text=True,
        )
        if out.returncode != 0:
            raise RuntimeError(f"実行の一覧が読めません: {wf}: {out.stderr.strip()[:200]}")
        self._runs[wf] = json.loads(out.stdout or "[]")
        return self._runs[wf]

    def stopped(self):
        """公式サイトに拒否されて、取得が停止中か。停止の目印(非公開側 boat-scenario-pro の fetch_stopped.flag)の中身を返す。無ければ None。
        読めないとき(鍵が無い・通信の失敗)も None(見張りは、止めない)"""
        tok = os.environ.get("BSP_TOKEN", "")
        if not tok:
            return None
        e = dict(os.environ)
        e["GH_TOKEN"] = tok
        out = subprocess.run(["gh", "api", "repos/REXLab3415/boat-scenario-pro/contents/fetch_stopped.flag", "--jq", ".content"],
                             capture_output=True, text=True, env=e)
        if out.returncode != 0:
            return None
        import base64
        try:
            return base64.b64decode(out.stdout.strip()).decode("utf-8", "replace") or "(中身なし)"
        except Exception:
            return "(読み取れません)"

    def resume_probe(self):
        """公式サイトを、礼儀正しい名乗り(連絡先つき)で1回だけ開く。200なら、停止の目印を消して True。拒否・失敗なら False(目印はそのまま)"""
        import urllib.request
        tok = os.environ.get("BSP_TOKEN", "")
        if not tok:
            return False
        url = "https://www.boatrace.jp/owpc/pc/race/index?hd=" + self.now.astimezone(JST).strftime("%Y%m%d") + "&jcd=02"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "BoatRexPro/1.0 (+mailto:sg34153415@gmail.com)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status != 200:
                    return False
        except Exception:
            return False
        e = dict(os.environ)
        e["GH_TOKEN"] = tok
        sha = subprocess.run(["gh", "api", "repos/REXLab3415/boat-scenario-pro/contents/fetch_stopped.flag", "--jq", ".sha"],
                             capture_output=True, text=True, env=e)
        if sha.returncode != 0 or not sha.stdout.strip():
            return False
        d = subprocess.run(["gh", "api", "-X", "DELETE", "repos/REXLab3415/boat-scenario-pro/contents/fetch_stopped.flag",
                            "-f", "message=見張り: 公式サイトを1回確認でき、停止の目印を消して再開", "-f", f"sha={sha.stdout.strip()}"],
                           capture_output=True, text=True, env=e)
        return d.returncode == 0

    def dispatch(self, wf, inputs):
        cmd = ["gh", "workflow", "run", wf, "--repo", REPO, "--ref", "main"]
        for k, v in inputs.items():
            cmd += ["-f", f"{k}={v}"]
        last = ""
        for n in range(1, 4):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0:
                self._runs.pop(wf, None)
                return True
            last = (r.stderr or r.stdout).strip()[:200]
            print(f"::warning::起動に失敗しました({wf}) {n}/3 {last}")
            if n < 3:
                import time
                time.sleep(20)
        print(f"::error title=起動できません::{wf}: {last}")
        return False


def tenbo_on():
    """tenbo_enabled.txt の最初の(# で始まらない)行が on のときだけ、展望の自動の起こし直しをする"""
    try:
        with open("tenbo_enabled.txt", encoding="utf-8") as f:
            for ln in f:
                v = ln.strip().lower()
                if v and not v.startswith("#"):
                    return v == "on"
    except OSError:
        pass
    return False


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(JST)


def decide(env):
    """起こすもの(actions)と、まだ終わっていない項目(pending)を返す。実際の起動は、呼び出し側が行う"""
    now = env.now
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    T = now.strftime("%Y%m%d")
    yday = now - timedelta(days=1)
    D = yday.strftime("%Y%m%d")
    Dd = yday.strftime("%Y-%m-%d")

    def inwin(h1, m1, h2, m2=0):
        return day0 + timedelta(hours=h1, minutes=m1) <= now < day0 + timedelta(hours=h2, minutes=m2)

    def busy(wf):
        for r in env.runs(wf):
            if r.get("status") in ACTIVE:
                return True
            if now - parse_ts(r["createdAt"]) < timedelta(minutes=RECENT_MIN):
                return True
        return False

    def fails(wf, since):
        return sum(1 for r in env.runs(wf) if r.get("conclusion") == "failure" and parse_ts(r["createdAt"]) >= since)

    def cfails(wf, since):
        """新しい実行から順に、成功が出るまでの、連続した失敗の数。時間切れで「続きが要る」と止まった回は、成功として終わるので、数えない"""
        n = 0
        for r in sorted(env.runs(wf), key=lambda x: x["createdAt"], reverse=True):
            if parse_ts(r["createdAt"]) < since:
                break
            if r.get("conclusion") == "failure":
                n += 1
            elif r.get("conclusion") == "success":
                break
        return n

    def manual_starts(wf, since):
        return sum(1 for r in env.runs(wf) if r.get("event") == "workflow_dispatch" and parse_ts(r["createdAt"]) >= since)

    actions, pending, notes = [], [], []
    resumed_now = False
    try:
        stop_text = env.stopped() if hasattr(env, "stopped") else None
    except Exception as e:      # 停止の目印の確認が壊れても、見張り全体は止めない
        print(f"::warning::停止の目印を確認できませんでした: {type(e).__name__}")
        stop_text = None
    if stop_text:
        # 停止の目印が付いてからの経過で、2・6・12・24・48時間後の見張りの回だけ、公式に1回だけ確認する(礼儀として、間をあける)。
        # 通常に読めたら、目印を消して再開する。まだ拒否されるなら、そのまま止めて、メールで知らせる
        age = flag_age_hours(stop_text, now)
        if age is not None and any(h <= age < h + 1 for h in (2, 6, 12, 24, 48)) and hasattr(env, "resume_probe"):
            try:
                resumed = env.resume_probe()
            except Exception:
                resumed = False
            if resumed:
                notes.append(f"公式サイトに、確認の1回のアクセスができたので、停止の目印を消して再開しました(目印から約{age:.0f}時間後)")
                stop_text = None
                resumed_now = True
            else:
                notes.append(f"目印から約{age:.0f}時間後に、公式サイトを1回確認しましたが、まだ読めないため、停止を続けます")
    if stop_text:
        first = " ".join(stop_text.split())[:140]
        pending.append(f"公式サイトから拒否されて、取得が停止中です(目印の中身: {first})。2・6・12・24・48時間後に、1回だけ確認して、読めれば自動で再開します")
        notes.append("停止の目印があるため、公式に触れる項目(毎日の更新・全レース検証の取り直し)は、再開するまで起こしません")

    def handle(key, label, report, wfs, since, limit, wf, inputs, ok, consec=False):
        """ok=True なら終わっている。wfs=動いていたら待つ実行、wf=起こす実行。consec=True なら、失敗の数え方を「連続した失敗」にする"""
        if ok:
            return
        if report:
            pending.append(f"{label}")
        if any(busy(w) for w in wfs):
            notes.append(f"{key}: 実行中か、起動直後のため、待ちます")
            return
        n = sum((cfails if consec else fails)(w, since) for w in set(wfs + [wf]))
        if n >= limit:
            notes.append(f"{key}: 失敗が{n}回に達したため、自動の起動は止めます")
            if report:
                pending[-1] += "(自動のやり直しは上限に達しました。人の確認が要ります)"
            return
        starts = [parse_ts(r["createdAt"]) for r in env.runs(wf)]
        if starts:
            gap = min(20 * 2 ** n, 120)      # 失敗0回=20分・1回=40分・2回=80分・3回以上=120分
            since_last = (now - max(starts)).total_seconds() / 60
            if since_last < gap:
                notes.append(f"{key}: 前の起動から{since_last:.0f}分。失敗{n}回のため、{gap}分あけてから、やり直します")
                return
        actions.append((key, wf, inputs))

    # 1. 答え合わせ動画(前日分)
    if inwin(0, 10, 19) and not stop_text:
        handle("video", f"答え合わせショート({D})が、まだ上がっていません", True,
               ["allrace-run-public.yml", "video.yml"], day0, 12,
               "allrace-run-public.yml", {"date": Dd}, env.rec(D + "_short") is not None, consec=True)

    # 2. 出走表サイトの更新(今日の毎日の更新が、成功したか)
    if inwin(7, 10, 19) and not stop_text:
        t0 = day0 + timedelta(hours=6, minutes=50)
        ok = any(r.get("conclusion") == "success" and parse_ts(r["createdAt"]) >= t0 for r in env.runs("daily-public.yml"))
        handle("daily", f"出走表サイトの毎日の更新({T})が、まだ成功していません", True,
               ["daily-public.yml", "allrace-run-public.yml"], t0, 12, "daily-public.yml", {}, ok)

    # 2b. 答え合わせショート(前日分。横動画は上がっているのに、ショートだけ無いとき)
    if inwin(0, 40, 19) and env.rec(D) is not None:
        handle("short", f"答え合わせショート({D})が、まだ上がっていません", True,
               ["short.yml", "video.yml"], day0, 12, "short.yml", {"date": Dd, "voice": "voicevox"},
               env.rec(D + "_short") is not None)

    # 3. Instagram(前日分。ショートができているときだけ)
    if inwin(6, 10, 20) and env.rec(D + "_short") is not None:
        ok = env.rec(D + "_ig") is not None and env.rec(D + "_ig_thumb") is not None
        handle("ig", f"Instagram({D}分)が、まだ投稿されていません", True,
               ["instagram-reel.yml", "video.yml"], day0, 12, "instagram-reel.yml", {"mode": "post", "date": Dd}, ok)

    # 4. Xの投稿文メール(前日分。動画の公開から10分たってから)
    if inwin(6, 10, 12):
        v = env.rec(D)
        ready = v is not None
        if ready and v.get("publishAt"):
            ready = now >= parse_ts(v["publishAt"]) + timedelta(minutes=10)
        if ready and env.rec(D + "_mail") is None and manual_starts("x-mail.yml", day0) < 12:
            handle("xmail", "Xの投稿文メール", False, ["x-mail.yml"], day0, 12, "x-mail.yml", {"date": Dd}, False)

    # 5. 出走表サイトの紹介(今日分)
    if inwin(10, 10, 19):
        ok = env.rec(T + "_site_ig") is not None and env.rec(T + "_site_mail") is not None
        if not ok and manual_starts("site-post.yml", day0) < 12:
            handle("sitepost", f"出走表サイトの紹介({T})が、まだ投稿されていません", True,
                   ["site-post.yml"], day0, 12, "site-post.yml", {}, False)
        elif not ok:
            pending.append(f"出走表サイトの紹介({T})が、まだ投稿されていません(自動のやり直しは上限に達しました)")

    # 9. 買い目の画像メール(今日分。noteに貼る用)。毎日の更新が成功したあとに自動で動くが、その回が動かなかった・失敗したときに、起こし直す
    if inwin(7, 10, 19):
        ok = env.rec(T + "_note_mail") is not None
        if not ok and manual_starts("note-mail.yml", day0) < 12:
            handle("notemail", f"買い目の画像メール({T})が、まだ送られていません", True,
                   ["note-mail.yml"], day0, 12, "note-mail.yml", {}, False)
        elif not ok:
            pending.append(f"買い目の画像メール({T})が、まだ送られていません(自動のやり直しは上限に達しました)")

    # 6. 紹介ショート(今日分)
    if inwin(12, 10, 19):
        ok = env.rec(T + "_newsshort") is not None
        if not ok and manual_starts("news-short.yml", day0) < 12:
            handle("newsshort", f"出走表サイト紹介ショート({T})が、まだ投稿されていません", True,
                   ["news-short.yml"], day0, 12, "news-short.yml", {"voice": "voicevox"}, False)
        elif not ok:
            pending.append(f"出走表サイト紹介ショート({T})が、まだ投稿されていません(自動のやり直しは上限に達しました)")

    # 7. ツール紹介ショート(今日分)
    if False and inwin(15, 10, 19, 30):      # ツール紹介ショートは廃止
        ok = env.rec(T + "_toolshort") is not None
        if not ok and manual_starts("tool-short.yml", day0) < 12:
            handle("toolshort", f"ツール紹介ショート({T})が、まだ投稿されていません", True,
                   ["tool-short.yml"], day0, 12, "tool-short.yml", {"voice": "voicevox"}, False)
        elif not ok:
            pending.append(f"ツール紹介ショート({T})が、まだ投稿されていません(自動のやり直しは上限に達しました)")

    # 8. 厳選5Rの展望(今日分)。自動投稿を有効にしたとき(tenbo_enabled.txt が on)だけ。
    #    材料は、今日の毎日の更新(3:00・7:00)が成功してから。公開の締め切りは8:00(最初のレースの締切は8:35)。
    if inwin(3, 15, 8) and tenbo_on():
        t0 = day0 + timedelta(hours=2, minutes=50)
        data_ok = any(r.get("conclusion") == "success" and parse_ts(r["createdAt"]) >= t0 for r in env.runs("daily-public.yml"))
        ok = env.rec(T + "_tenbo") is not None
        if data_ok:
            handle("tenbo", f"厳選5Rの展望({T})が、まだ上がっていません", True,
                   ["tenbo.yml", "daily-public.yml"], day0, 12, "tenbo.yml", {"date": now.strftime("%Y-%m-%d"), "auto": "true"}, ok, consec=True)
        elif not ok and now >= day0 + timedelta(hours=4, minutes=45):
            pending.append(f"厳選5Rの展望({T})の材料になる、今日の毎日の更新が、まだ成功していません")

    # 公式の停止中にも、毎日の更新は「緑」で終わる(今ある分を公開するだけ)。再開した直後は、その緑を理由に飛ばさず、必ず1回、取り直して更新する
    if resumed_now and not busy("daily-public.yml") and not any(a[0] == "daily" for a in actions):
        actions.append(("daily", "daily-public.yml", {}))
    return actions, pending, notes, bool(stop_text)


def flag_age_hours(text, now):
    """停止の目印の1行目(例: 2026-12-13 05:00:00 UTC)から、いままでの時間(時間)。読めなければ None"""
    try:
        t = datetime.strptime(text.strip().splitlines()[0].replace(" UTC", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return (now - t).total_seconds() / 3600
    except Exception:
        return None


def want_mail(now, pending, stopped=False):
    """7時台・12時台・19時台の最初の回(分が10〜40のとき)だけ、まだ終わっていない項目があれば、メールを送る。
    公式の拒否で停止中のときは、3時台・5時台にも送る(3:00の更新が動かなかったことを、早く知らせるため)"""
    if not pending or not (10 <= now.minute < 40):
        return False
    return now.hour in (7, 12, 19) or (stopped and now.hour in (3, 5))


def send_mail(pending):
    env = dict(os.environ)
    env["WORKFLOW_NAME"] = "見張り(まだ終わっていない項目があります)"
    env["NOTE"] = "次の項目が、まだ終わっていません。自動で、やり直しています。上限に達した項目は、人の確認が要ります。\n\n" + "\n".join("・" + p for p in pending)
    subprocess.run([sys.executable, "notify_fail.py"], env=env)


def main():
    env = Env()
    print(f"見張り: 日本時間 {env.now.strftime('%Y-%m-%d %H:%M')}")
    try:
        actions, pending, notes, stopped = decide(env)
    except Exception as e:
        print(f"::error title=見張りが判断できません::{type(e).__name__}: {str(e)[:200]}")
        try:
            send_mail([f"見張り自身が壊れています({type(e).__name__}: {str(e)[:120]})。更新・投稿の起こし直しが、止まっています"])
        except Exception:
            pass
        return 1
    for n in notes:
        print("::notice::" + n)
    bad = 0
    for key, wf, inputs in actions:
        print(f"::warning::{key}: 終わっていないため、{wf} を起動します {inputs}")
        if not env.dispatch(wf, inputs):
            bad += 1
    if not actions:
        print("::notice::起動するものは、ありません")
    for p in pending:
        print("::notice::未完了: " + p)
    if want_mail(env.now, pending, stopped):
        send_mail(pending)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
