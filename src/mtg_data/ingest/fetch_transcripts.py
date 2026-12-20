"""
fetch-transcripts: pull YouTube transcripts for coverage, deck techs and VODs.

    python mtg.py fetch-transcripts <url-or-id> [<url-or-id> ...]
    python mtg.py fetch-transcripts "https://www.youtube.com/playlist?list=..." --limit 20
    python mtg.py fetch-transcripts "https://www.youtube.com/@DuelCastMTG/videos" --match "Uro|Kefka"

Takes video URLs, bare video IDs, playlist URLs and channel URLs. Playlists
and channels are listed with yt-dlp (titles only, no download).

Transcripts come from youtube-transcript-api first. Until 2026-12-18 the
plugin used yt-dlp's subtitle download alone, and YouTube now answers that with
HTTP 429 after a handful of videos, from any machine. yt-dlp is kept as the
fallback. Each transcript is written as <id>.txt in the transcripts folder,
and index.json beside it records the title, channel, date, word count and
which source supplied it. Videos already on file are skipped unless you pass
--refresh.

Exit codes: 0 every video was fetched or already on file, 1 couldn't run
(a library is missing), 2 ran but some videos failed. The failures are listed
with their reasons.
"""

import argparse
import datetime
import json
import os
import re
import sys
import time

from mtg_data.core.paths import ROOT_DIR

ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|^)([A-Za-z0-9_-]{11})(?:[&?#/]|$)")


def video_id(text):
    """The 11-character video ID in a URL or bare ID, or None."""
    m = ID_RE.search(text.strip())
    return m.group(1) if m else None


def is_listing(text):
    return any(k in text for k in ("list=", "/@", "/channel/", "/c/", "/user/", "/videos", "/playlist"))


def list_videos(url, limit=None):
    """[(id, title, channel)] for a playlist or channel, via yt-dlp's flat extraction."""
    import yt_dlp

    opts = {"extract_flat": True, "quiet": True, "skip_download": True, "no_warnings": True}
    if limit:
        opts["playlistend"] = limit
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    out = []
    for e in info.get("entries") or []:
        if e and e.get("id") and len(e["id"]) == 11:
            out.append((e["id"], e.get("title") or "", e.get("channel") or info.get("channel") or info.get("uploader")))
    return out


def stamp(seconds):
    t = int(seconds)
    return f"[{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}]" if t >= 3600 else f"[{t // 60}:{t % 60:02d}]"


def from_transcript_api(vid, lang, timestamps=False):
    from youtube_transcript_api import YouTubeTranscriptApi

    parts = YouTubeTranscriptApi().fetch(vid, languages=[lang, f"{lang}-US", f"{lang}-GB"])
    if timestamps:
        return "\n".join(f"{stamp(p.start)} {p.text.replace(chr(10), ' ')}" for p in parts)
    return " ".join(p.text.replace("\n", " ") for p in parts)


def from_yt_dlp(vid, lang, workdir, timestamps=False):
    import yt_dlp

    opts = {
        "skip_download": True,
        "writeautomaticsub": True,
        "writesubtitles": True,
        "subtitleslangs": [lang],
        "subtitlesformat": "vtt",
        "outtmpl": os.path.join(workdir, "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"https://www.youtube.com/watch?v={vid}"])
    path = os.path.join(workdir, f"{vid}.{lang}.vtt")
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    os.remove(path)
    return clean_vtt(raw, timestamps)


def _cue_start(line):
    """Seconds at the start of a VTT cue line like '00:01:02.500 --> ...' or '01:02.500 --> ...'."""
    parts = line.split("-->")[0].strip().split(":")
    try:
        nums = [float(x) for x in parts]
    except ValueError:
        return None
    while len(nums) < 3:
        nums.insert(0, 0.0)
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


def clean_vtt(raw, timestamps=False):
    out, last, cue = [], "", None
    for ln in raw.split("\n"):
        if "-->" in ln:
            cue = _cue_start(ln)
            continue
        if ln.startswith("WEBVTT") or ln.strip().startswith(("Kind:", "Language:")) or not ln.strip():
            continue
        ln = re.sub(r"<[^>]+>", "", ln).strip()
        if ln and ln != last:
            out.append(f"{stamp(cue)} {ln}" if timestamps and cue is not None else ln)
            last = ln
    if timestamps:
        return "\n".join(out)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def _args(argv=None):
    p = argparse.ArgumentParser(prog="mtg fetch-transcripts", description=__doc__.split("\n\n")[0])
    p.add_argument("inputs", nargs="+", help="video URLs or IDs, playlist URLs, channel URLs")
    p.add_argument("--out", help="folder for the transcripts (default: transcripts/ in the checkout)")
    p.add_argument("--lang", default="en")
    p.add_argument("--limit", type=int, help="newest N videos from each playlist or channel")
    p.add_argument("--match", help="only listed videos whose title matches this regex (case-insensitive)")
    p.add_argument("--sleep", type=float, default=2.0, help="seconds between videos (default 2)")
    p.add_argument("--refresh", action="store_true", help="fetch again even if a transcript is on file")
    p.add_argument(
        "--timestamps",
        action="store_true",
        help="one line per caption with its start time, for VOD reviews (writes <id>.ts.txt)",
    )
    return p.parse_args(argv)


def main(argv=None):
    a = _args(argv)
    try:
        import youtube_transcript_api  # noqa: F401
    except ImportError:
        print(
            "fetch-transcripts: needs youtube-transcript-api. "
            "Install it with: python -m pip install youtube-transcript-api yt-dlp",
            file=sys.stderr,
        )
        return 1
    out = a.out or os.path.join(ROOT_DIR, "transcripts")
    os.makedirs(out, exist_ok=True)
    index_path = os.path.join(out, "index.json")
    try:
        with open(index_path, encoding="utf-8") as fh:
            index = json.load(fh)
    except (OSError, ValueError):
        index = {}

    todo, failed = [], []
    for item in a.inputs:
        if is_listing(item):
            try:
                rows = list_videos(item, a.limit)
            except Exception as e:  # yt-dlp raises its own error types
                failed.append((item, f"couldn't list: {e}"))
                continue
            if a.match:
                rows = [r for r in rows if re.search(a.match, r[1], re.I)]
            todo += rows
        else:
            vid = video_id(item)
            if vid:
                todo.append((vid, index.get(vid, {}).get("title", ""), index.get(vid, {}).get("channel")))
            else:
                failed.append((item, "no video ID in it"))

    fetched, skipped = 0, 0
    seen = set()
    for vid, title, channel in todo:
        if vid in seen:
            continue
        seen.add(vid)
        path = os.path.join(out, f"{vid}.ts.txt" if a.timestamps else f"{vid}.txt")
        if os.path.exists(path) and not a.refresh:
            skipped += 1
            continue
        text, source, reasons = None, None, []
        for name, fn, args in (
            ("youtube-transcript-api", from_transcript_api, (vid, a.lang, a.timestamps)),
            ("yt-dlp", from_yt_dlp, (vid, a.lang, out, a.timestamps)),
        ):
            try:
                text = fn(*args)
                source = name
                break
            except Exception as e:  # both libraries raise many types; record and try the next
                reasons.append(f"{name}: {type(e).__name__}: {str(e).splitlines()[0][:120] if str(e) else ''}")
        if not text:
            failed.append((vid, "; ".join(reasons) or "empty transcript"))
            continue
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        index[vid] = {
            "title": title,
            "channel": channel,
            "source": source,
            "words": len(text.split()),
            "fetched": datetime.date.today().isoformat(),
        }
        with open(index_path, "w", encoding="utf-8") as fh:
            json.dump(index, fh, indent=1, ensure_ascii=False)
        fetched += 1
        print(f"  {vid}  {len(text.split()):>6} words  {title[:70]}")
        time.sleep(a.sleep)

    print(f"fetch-transcripts: {fetched} fetched, {skipped} already on file, {len(failed)} failed -> {out}")
    for item, why in failed:
        print(f"  FAILED {item}: {why}", file=sys.stderr)
    if any("IpBlocked" in why or "429" in why for _, why in failed):
        print(
            "  YouTube is blocking this machine's address. Cloud and sandbox addresses get blocked after a "
            "dozen or so videos; run the command on your own computer, or wait an hour and rerun "
            "(what's on file is skipped).",
            file=sys.stderr,
        )
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
