"""Matchup Lab's pages in a real browser. The other tests read the scripts; two faults that got past them on 2026-12-28 show only here:
a style for one page that squashed another's, and a script that ran before the one it needed.

It uses the browser the scrapers use (`python -m playwright install chromium`), and skips where there isn't one, except on GitHub."""

import importlib.machinery
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from test_lab_data import home  # noqa: F401
from test_prep import BLUE, FMT, RED, SIDE, _deck, _event, _quiet, _write  # noqa: F401

from mtg_data.core import workspace

HERE = Path(__file__).parent


def _playwright():
    """(node, playwright) from the Python package, which carries both, or else the ones on this machine."""
    spec = importlib.machinery.PathFinder.find_spec("playwright")  # past any stand-in another test left behind
    for folder in (spec.submodule_search_locations or []) if spec else []:
        driver = Path(folder) / "driver"
        node = driver / ("node.exe" if os.name == "nt" else "node")
        if node.exists() and (driver / "package" / "index.js").exists():
            return str(node), str(driver / "package")
    return shutil.which("node"), "playwright"


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize("phone", [False, True], ids=["pc", "phone"])
def test_every_page_holds_up_in_a_browser(monkeypatch, phone):
    from mtg_data.ingest import refresh
    from mtg_data.sim import cardpool, lab_data, lab_server

    def offline(*_a, **_k):
        raise RuntimeError("Card data wouldn't download from mtgjson.com (offline), and there's no earlier copy to use.")

    rows = [("Red Deck", RED, SIDE), ("Blue Deck", BLUE, SIDE), ("Green Deck", _deck("G"), SIDE), ("Black Deck", _deck("B"), SIDE)] * 8
    _write(Path(workspace.formats()[FMT]["scrapes"]), *[_event(rows, f"2026-12-{d}", url=f"m/{d}", bracket=[]) for d in ("04", "18", "20")])
    monkeypatch.setattr(cardpool, "load_atomic", offline)
    monkeypatch.setattr(refresh, "can_browse", lambda: False)
    monkeypatch.setattr(lab_server, "PHONE", phone)
    monkeypatch.setattr(lab_data, "PHONE", phone)
    httpd = lab_server.Server(("127.0.0.1", 0), lab_server.handler_for(lab_server.Lab()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    node, playwright = _playwright()
    try:
        done = subprocess.run([node or "node", str(HERE / "pages.js"), f"http://127.0.0.1:{httpd.server_address[1]}", playwright, *["phone"] * phone],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)  # fmt: skip
    except FileNotFoundError:
        done = subprocess.CompletedProcess([], 3, "no browser: node isn't installed", "")
    finally:
        httpd.shutdown()
    if (done.returncode == 3 or "Cannot find module" in done.stderr) and not os.environ.get("CI"):
        pytest.skip(done.stdout.strip() or "Playwright isn't installed")
    assert done.returncode == 0, done.stdout + done.stderr[-2000:]
