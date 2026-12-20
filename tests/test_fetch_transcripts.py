"""
fetch-transcripts. Before 2.3.0 the plugin pulled transcripts with yt-dlp
alone, and from 2026-12-18 YouTube answered that with HTTP 429 after a handful
of videos, from the sandbox and from Windows alike. youtube-transcript-api
fetched all 14 that had failed. These pin the order (transcript API first,
yt-dlp second), the skip-what's-on-file rule, and that a failure is reported,
not swallowed.
"""

import json
import sys
import types

import pytest

from mtg_data.ingest import fetch_transcripts as ft


def test_video_ids_come_out_of_every_url_shape():
    for url in (
        "https://www.youtube.com/watch?v=7f_InujQ0LY",
        "https://youtu.be/7f_InujQ0LY",
        "https://www.youtube.com/watch?v=7f_InujQ0LY&t=120s",
        "7f_InujQ0LY",
        "https://www.youtube.com/live/7f_InujQ0LY",
    ):
        assert ft.video_id(url) == "7f_InujQ0LY", url
    assert ft.video_id("not a video") is None


def test_playlists_and_channels_are_listings():
    assert ft.is_listing("https://www.youtube.com/playlist?list=PLVLH5GSqx5fs")
    assert ft.is_listing("https://www.youtube.com/@DuelCastMTG/videos")
    assert not ft.is_listing("https://www.youtube.com/watch?v=7f_InujQ0LY")


def test_vtt_cleaning_drops_timing_and_repeats():
    raw = (
        "WEBVTT\nKind: captions\n\n00:00.000 --> 00:01.000\nhello <c>there</c>\n\n"
        "01:02:03.000 --> 01:02:04.000\nhello there\nnext"
    )
    assert ft.clean_vtt(raw) == "hello there next"
    assert ft.clean_vtt(raw, timestamps=True) == "[0:00] hello there\n[1:02:03] next"


@pytest.fixture
def fake_api(monkeypatch):
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", types.ModuleType("youtube_transcript_api"))
    monkeypatch.setattr(ft.time, "sleep", lambda s: None)


def test_falls_back_to_yt_dlp_and_records_the_source(tmp_path, monkeypatch, fake_api):
    def api_fails(vid, lang, ts):
        raise RuntimeError("blocked")

    monkeypatch.setattr(ft, "from_transcript_api", api_fails)
    monkeypatch.setattr(ft, "from_yt_dlp", lambda vid, lang, out, ts: "words from yt-dlp")
    assert ft.main(["7f_InujQ0LY", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "7f_InujQ0LY.txt").read_text(encoding="utf-8") == "words from yt-dlp"
    assert json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))["7f_InujQ0LY"]["source"] == "yt-dlp"


def test_transcript_api_is_tried_first(tmp_path, monkeypatch, fake_api):
    monkeypatch.setattr(ft, "from_transcript_api", lambda vid, lang, ts: "from the api")

    def must_not_run(*a):
        raise AssertionError("yt-dlp ran although the API worked")

    monkeypatch.setattr(ft, "from_yt_dlp", must_not_run)
    assert ft.main(["7f_InujQ0LY", "--out", str(tmp_path)]) == 0


def test_a_video_on_file_is_skipped_and_a_failure_exits_2(tmp_path, monkeypatch, fake_api, capsys):
    (tmp_path / "7f_InujQ0LY.txt").write_text("already here", encoding="utf-8")

    def fails(*a):
        raise RuntimeError("HTTP Error 429")

    monkeypatch.setattr(ft, "from_transcript_api", fails)
    monkeypatch.setattr(ft, "from_yt_dlp", fails)
    assert ft.main(["7f_InujQ0LY", "oKTai-cATrM", "--out", str(tmp_path)]) == 2
    assert (tmp_path / "7f_InujQ0LY.txt").read_text(encoding="utf-8") == "already here"
    err = capsys.readouterr().err
    assert "oKTai-cATrM" in err and "429" in err
