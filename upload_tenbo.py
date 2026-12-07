#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""out/ にできた展望動画(tenbo_日付.mp4)を、YouTubeに投稿する。既存の upload_youtube.py の部品を使う(既存のファイルは変えない)。
公開の決め方(youtube_privacy.txt が public / public_now のとき):
  ・朝4:30の15分より前 → 4:30の予約公開で上げる
  ・それ以降、8:00まで(最初のレースの締切 8:35 の前) → できた時点で、すぐ公開
  ・8:00を過ぎた・レースの日が過ぎた → 投稿しない(終了コード3。out/fail_note.txt に理由)
  ・--privacy private / unlisted を付けると、その公開設定で、予約なし・時刻の制限なしで上げる(確認用)
同じ日を二重に投稿しない: uploaded/日付_tenbo.json があれば飛ばす。--force のときだけ上げ直す。
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upload_youtube as U  # noqa: E402

JST = timezone(timedelta(hours=9))
PUBLISH_H, PUBLISH_M = 4, 30        # 予約公開の時刻(日本時間)
CUTOFF_H = 8                        # この時刻を過ぎたら、今日の展望は上げない
MIN_LEAD_MIN = 15                   # 予約まで、これより短いときは、予約せず、すぐ公開


def note(out, text):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "fail_note.txt"), "w", encoding="utf-8") as f:
        f.write(text)


def plan(date, privacy, override, now=None):
    """(YouTubeに渡す公開設定, 公開予定のUTC時刻 or None, 表示, 上げてよいか, 理由)"""
    now = (now or datetime.now(timezone.utc)).astimezone(JST)
    if override:
        return override, None, f"{override}(確認用・予約なし)", True, ""
    if privacy not in ("public", "public_now"):
        return privacy, None, f"{privacy}(youtube_privacy.txt のとおり)", True, ""
    race_day = datetime.strptime(date, "%Y%m%d").replace(tzinfo=JST)
    cutoff = race_day.replace(hour=CUTOFF_H)
    if now >= cutoff:
        return "", None, "", False, f"公開の締め切り(日本時間{CUTOFF_H}:00。最初のレースの締切は8:35)を過ぎたため、{date}の展望は上げていません。"
    target = race_day.replace(hour=PUBLISH_H, minute=PUBLISH_M)
    if privacy == "public" and target - now >= timedelta(minutes=MIN_LEAD_MIN):
        return "private", target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), target.strftime("%Y-%m-%d %H:%M") + "(日本時間)の予約公開", True, ""
    return "public", None, "すぐ公開", True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--privacy", default="auto", choices=["auto", "private", "unlisted"])
    args = ap.parse_args()
    date, out = args.date, args.out

    rec = os.path.join(HERE, "uploaded", f"{date}_tenbo.json")
    if os.path.exists(rec) and not args.force:
        print(f"::notice::{date} の展望は、すでに投稿済みです(uploaded/{date}_tenbo.json)。上げ直すときは、手動実行で「force」にチェックを入れてください")
        return 0
    mp4 = os.path.join(out, f"tenbo_{date}.mp4")
    meta_path = os.path.join(out, "tenbo_meta.json")
    if not os.path.exists(mp4) or os.path.getsize(mp4) < 500_000:
        note(out, "展望の動画ファイルが作れていません。")
        print("::error::投稿する動画がありません(または小さすぎます)。投稿しません")
        return 1
    if not os.path.exists(meta_path):
        note(out, "展望のタイトル・概要欄が作れていません。")
        print("::error::out/tenbo_meta.json がありません。投稿しません")
        return 1
    meta = json.load(open(meta_path, encoding="utf-8"))
    if meta.get("date") != date:
        print(f"::error::tenbo_meta.json の日付({meta.get('date')})が、動画の日付({date})と違います。投稿しません")
        return 1

    privacy = U.read_privacy()
    send_privacy, publish_at, label, ok, why = plan(date, privacy, "" if args.privacy == "auto" else args.privacy)
    if not ok:
        note(out, why)
        print(f"::error title=公開の締め切りを過ぎました::{why}")
        return 3
    miss = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
    if miss:
        print(f"::error::GitHubのシークレットがありません: {', '.join(miss)}")
        return 1

    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google.auth.exceptions import RefreshError
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    creds = Credentials(token=None, refresh_token=os.environ["YT_REFRESH_TOKEN"], client_id=os.environ["YT_CLIENT_ID"],
                        client_secret=os.environ["YT_CLIENT_SECRET"], token_uri="https://oauth2.googleapis.com/token", scopes=U.SCOPES)
    try:
        creds.refresh(Request())
    except RefreshError as e:
        note(out, "YouTubeの鍵(YT_REFRESH_TOKEN)が使えません。")
        print(f"::error::YouTubeの鍵が使えません({e})")
        return 1
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    title = meta["title"][:100].replace("<", "(").replace(">", ")")
    status = {"privacyStatus": send_privacy, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    if publish_at:
        status["publishAt"] = publish_at
    body = {"snippet": {"title": title, "description": U.clean_desc(meta["description"]), "tags": meta["tags"], "categoryId": "17",
                        "defaultLanguage": "ja", "defaultAudioLanguage": "ja"}, "status": status}
    print(f"[upload] {os.path.basename(mp4)} ({os.path.getsize(mp4) / 1e6:.1f} MB) → {label}\n[upload] タイトル: {title}", flush=True)
    try:
        resp = U.do_upload(youtube, mp4, body)
    except HttpError as e:
        note(out, "YouTubeへの投稿に失敗しました。")
        print(f"::error::YouTubeへの投稿に失敗しました: {e.resp.status} {e.content.decode('utf-8', errors='ignore')[:600]}")
        return 1
    vid = resp["id"]
    got_at = resp.get("status", {}).get("publishAt")
    print(f"[done] 投稿できました: https://youtu.be/{vid} (指定 {label} / 返ってきた設定 {resp.get('status', {}).get('privacyStatus', '?')} {got_at or ''})")
    if publish_at and not got_at:
        print("::warning::予約公開を指定しましたが、公開予定の日時が返ってきていません。YouTube Studioで確認してください")
    thumb = os.path.join(out, f"tenbo_thumbnail_{date}.jpg")
    thumb_note = "サムネイル: 作っていないので、付けていません"
    if os.path.exists(thumb):
        try:
            from googleapiclient.http import MediaFileUpload
            youtube.thumbnails().set(videoId=vid, media_body=MediaFileUpload(thumb, mimetype="image/jpeg")).execute()
            thumb_note = "サムネイル: 付けました"
        except HttpError as e:
            thumb_note = "サムネイル: 付けられませんでした(動画の投稿は成功しています)"
            print(f"::warning::サムネイルを付けられませんでした: {e.resp.status} {e.content.decode('utf-8', errors='ignore')[:300]}")
    os.makedirs(os.path.dirname(rec), exist_ok=True)
    with open(rec, "w", encoding="utf-8") as f:
        json.dump({"videoId": vid, "privacy": send_privacy, "publishAt": publish_at, "title": title,
                   "at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()) + " UTC"}, f, ensure_ascii=False, indent=1)
    sp = os.environ.get("GITHUB_STEP_SUMMARY")
    if sp:
        with open(sp, "a", encoding="utf-8") as f:
            f.write(f"### 展望をYouTubeに投稿しました({date})\n{label}\n\n- 動画: https://youtu.be/{vid}\n- 管理画面: https://studio.youtube.com/video/{vid}/edit\n- {thumb_note}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
