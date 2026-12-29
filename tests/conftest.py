import hashlib
import os
import sys

import pytest

# Tests import the package from src/ and the release tooling from scripts/,
# whatever directory pytest is launched from and whether or not the package is
# installed.
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("src", "scripts"):
    path = os.path.join(REPO_DIR, sub)
    if path not in sys.path:
        sys.path.insert(0, path)


def _config():
    folder = os.path.join(REPO_DIR, "config")
    out = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), "rb") as fh:
            out[name] = hashlib.sha256(fh.read()).hexdigest()
    return out


@pytest.fixture(autouse=True, scope="session")
def _tests_leave_config_alone():
    """On 2026-12-23 a test wrote its made-up fit over config/sim_fit_duel-commander.json, and the page quoted decks
    called A, B, C and D. Every test passed."""
    before = _config()
    yield
    assert _config() == before, "a test changed a file in config/"


@pytest.fixture(autouse=True)
def _runs_of_its_own(monkeypatch, tmp_path):
    """A test that plays a run keeps it in its own folder. In a checkout with a workspace it'd be on the user's list."""
    from mtg_data.sim import runs

    monkeypatch.setattr(runs, "folder", lambda fmt: str(tmp_path / "simulations"))


@pytest.fixture(autouse=True)
def _no_test_looks_for_a_connection(monkeypatch):
    """refresh asks whether the PC is online before it starts. A test that wants that answered no says so itself."""
    from mtg_data.ingest import refresh

    monkeypatch.setattr(refresh, "online", lambda *a, **k: True)
