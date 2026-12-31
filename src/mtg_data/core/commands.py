"""
Run one of the tool's own commands from another, as refresh and fetch-melee do.

On a PC each is a program of its own. An Android app can't start programs, so there it runs inside this one, given what
a fresh start would have: its own environment, its own arguments, and its own copy of every mtg_data module. Some of
them read their format as they load, so a second format in the same program would otherwise be read as the first.
"""

import gc
import importlib
import os
import subprocess
import sys
import traceback

from mtg_data.core.paths import PHONE, ROOT_DIR


def run(argv, env, timeout=None, exe=None):
    """The command's exit code. argv: ["fetch-mtgo", "--format", "Modern"]. exe: another Python to use, on a PC."""
    if PHONE:
        return inside(argv, env)
    full = [exe or sys.executable, "-u", "-m", "mtg_data", *argv]
    return subprocess.run(full, cwd=ROOT_DIR, env=env, timeout=timeout).returncode


def _ours():
    return {k: m for k, m in sys.modules.items() if k == "mtg_data" or k.startswith("mtg_data.")}


def _become(env):
    for k in set(os.environ) - set(env):
        del os.environ[k]
    os.environ.update(env)


def inside(argv, env):
    modules, before, args = _ours(), dict(os.environ), sys.argv
    for k in modules:
        del sys.modules[k]
    _become(env)
    try:
        return importlib.import_module("mtg_data.cli").main(list(argv))
    except SystemExit as e:  # what Python makes of one when a program ends on it
        if e.code is None or isinstance(e.code, int):
            return e.code or 0
        print(e.code, flush=True)
        return 1
    except Exception:
        traceback.print_exc(file=sys.stdout)
        return 1
    finally:
        for k in _ours():
            del sys.modules[k]
        sys.modules.update(modules)
        _become(before)
        sys.argv = args
        gc.collect()  # a step holds a format's cards, and Android closes an app that holds too much
