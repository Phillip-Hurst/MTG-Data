"""The phone's own browser, standing in for the one Playwright drives on a PC.

melee_scraper.py and melee_search.py read melee.gg the same way in both places: this has as much of Playwright's page
as they use, and no more. Underneath is a web view in a window you can see (MeleeActivity.kt), going by its own name,
with page.js in the page. If melee.gg asks whether you're a person, you can answer it there.

install() puts it where "from playwright.sync_api import ..." finds it, in the program that runs updates and nowhere
else.
"""

import importlib.machinery
import itertools
import json
import sys
import time
import types

PIECE = 200_000  # characters of an answer read at a time: some are megabytes
PERSON = 120  # seconds somebody gets to answer "are you a person"
WORDS = {"/Search": "Looking for events", "/Tournament/": "Reading events", "/Decklist/": "Reading decklists"}
glass = None  # the window itself: Window.kt in the app, and something else in the tests


class Error(Exception):
    pass


class TimeoutError(Error):
    pass


class Closed(SystemExit):
    """Somebody closed the window, or it never came up. Not an Exception: there's nothing to try again."""


def _tell(got):
    """What the window says of itself: {"closed": why, "loading": bool, "status": what the site answered, "error"}."""
    state = json.loads(got)
    if state.get("closed"):
        raise Closed(state["closed"])
    return state


class Response:
    def __init__(self, url, status, body=None, content_type=""):
        self.url, self.status, self._body, self.headers = url, status, body, {"content-type": content_type}

    def json(self):
        return json.loads(self._body)


class Request:
    def __init__(self, url, body):
        self.url, self.post_data = url, body


class Page:
    def __init__(self):
        self._heard, self._ids, self._doing = {"request": [], "response": []}, itertools.count(1), ""
        _tell(glass.open())

    # ----------------------------------------------------------------------------------------- talking to the page
    def _js(self, code):
        _tell(glass.state())
        got = glass.js(code)
        return json.loads(got) if got else None

    def evaluate(self, code, arg=None, timeout=60000):
        """What some JavaScript comes to: an expression, or a function and what to give it. It can be a promise."""
        n, end = next(self._ids), time.time() + timeout / 1000
        work = f"() => {{ const f = ({code}); return typeof f === 'function' ? f({json.dumps(arg)}) : f; }}"
        if self._js(f"window.__lab ? (__lab.run({n}, {work}), 1) : 0") != 1:
            raise Error("the page isn't ready, or it's gone")
        while (size := self._js(f"window.__lab ? __lab.size({n}) : -2")) == -1:
            if time.time() > end:
                raise TimeoutError(f"the page took longer than {timeout // 1000} s to answer")
            time.sleep(0.1)
        if size in (None, -2):
            raise Error("the page went somewhere else before it answered")
        text = "".join(self._js(f"__lab.piece({n}, {i}, {i + PIECE})") for i in range(0, size, PIECE))
        self._js(f"__lab.drop({n})")
        self._listen()
        got = json.loads(text)
        if "wrong" in got:
            raise Error(got["wrong"])
        return got["ok"]

    def _listen(self):
        """Pass on what the page has asked for and been sent since last time."""
        for x in self._js("window.__lab ? __lab.take() : []") or []:
            if x["kind"] == "request":
                what = Request(x["url"], x["body"])
            else:
                what = Response(x["url"], x["status"], x["body"], x["type"])
            for heard in self._heard[x["kind"]]:
                heard(what)

    def on(self, kind, heard):
        self._heard[kind].append(heard)

    def _until(self, ready, timeout, what):
        end = time.time() + timeout / 1000
        while not (got := ready()):
            if time.time() > end:
                raise TimeoutError(f"{what} didn't come in {timeout / 1000:.0f} s")
            time.sleep(0.2)
        return got

    # ----------------------------------------------------------------------------------------- going somewhere
    def goto(self, url, wait_until="load", timeout=30000):
        what = next((words for part, words in WORDS.items() if part in url), "Reading")
        self._doing = f"{what} on melee.gg"
        _tell(glass.go(url))
        return self._arrive(wait_until, timeout)

    def reload(self, wait_until="load", timeout=30000):
        return self.goto(self._js("location.href"), wait_until, timeout)

    def _arrive(self, wait_until, timeout):
        end, person = time.time() + timeout / 1000, None
        while True:
            state = _tell(glass.state())
            if state.get("error"):
                raise Error(state["error"])
            if state["status"] >= 400:  # turned away, or asked if you're a person, which sends the page round again
                if person is None:
                    person = time.time() + PERSON
                    glass.reveal(True)  # the page itself, so somebody can answer it
                    glass.say(f"melee.gg answered {state['status']}. If it asks if you're a person, answer it below.")
                if time.time() > person:
                    glass.reveal(False)
                    return Response(url="", status=state["status"])
            elif not state["loading"] and self._js("!!window.__lab"):
                break
            elif person is None and time.time() > end:
                raise TimeoutError(f"melee.gg didn't open in {timeout // 1000} s")
            time.sleep(0.25)
        if person is not None:
            glass.reveal(False)
        glass.say(self._doing)
        if wait_until == "networkidle":
            self.wait_for_load_state("networkidle", timeout)
        self._listen()
        return Response(url="", status=state["status"] or 200)

    def wait_for_load_state(self, state="load", timeout=30000):
        try:
            self._until(lambda: self._js("!!window.__lab && __lab.still()"), timeout, "a quiet page")
        finally:
            self._listen()

    # ----------------------------------------------------------------------------------------- what's on it
    def locator(self, selector):
        return Locator(self, selector)

    def wait_for_selector(self, selector, state="visible", timeout=30000):
        each = "__lab.shown(e)" if state == "visible" else "true"
        there = f"!!window.__lab && __lab.all({json.dumps(selector)}).some(e => {each})"
        self._until(lambda: self._js(there), timeout, selector)

    def wait_for_function(self, code, arg=None, timeout=30000):
        self._until(lambda: self.evaluate(code, arg), timeout, "what it was waiting for")

    def eval_on_selector_all(self, selector, code):
        return self.evaluate(f"() => ({code})(__lab.all({json.dumps(selector)}))")

    def inner_text(self, selector):
        return self.locator(selector).inner_text()

    def title(self):
        return self._js("document.title") or ""

    def is_closed(self):
        return bool(json.loads(glass.state()).get("closed"))

    def show_progress(self, done, total, what):
        """Not Playwright's: the window's bar (core/progress.py tells it)."""
        glass.progress(int(done), int(total), str(what))


class Locator:
    def __init__(self, page, selector, at=0):
        self._page, self._selector, self._at = page, selector, at

    def _one(self, does, missing="null"):
        it = f"window.__lab && __lab.all({json.dumps(self._selector)})[{self._at}]"
        return self._page._js(f"((e) => e ? {does} : {missing})({it})")

    @property
    def first(self):
        return Locator(self._page, self._selector)

    def count(self):
        return self._page._js(f"window.__lab ? __lab.all({json.dumps(self._selector)}).length : 0")

    def all(self):
        return [Locator(self._page, self._selector, i) for i in range(self.count())]

    def is_visible(self, timeout=None):
        return bool(self._one("__lab.shown(e)", "false"))

    def click(self):
        if not self._one("(e.scrollIntoView({ block: 'center' }), e.click(), true)", "false"):
            raise Error(f"there's no {self._selector} to press")

    def inner_text(self):
        got = self._one("e.innerText")
        if got is None:
            raise Error(f"there's no {self._selector}")
        return got

    def get_attribute(self, name):
        return self._one(f"e.getAttribute({json.dumps(name)})")


class Context:
    def __init__(self, **how):
        if how.get("user_agent"):
            raise Error("the app's browser goes by its own name")

    def grant_permissions(self, permissions, origin=None):
        pass  # the window has none to give: melee.gg asks where you are, and a web view says no

    def new_page(self):
        return Page()

    def close(self):
        pass


class Browser:
    def new_context(self, **how):
        return Context(**how)

    def close(self):
        glass.close()


class _Playwright:
    """with sync_playwright() as pw: pw.chromium.launch()"""

    @property
    def chromium(self):
        return self

    def launch(self, channel=None, headless=True):
        _tell(glass.open())
        return Browser()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        glass.close()


def sync_playwright():
    return _Playwright()


def install(window):
    global glass
    glass = window
    here = sys.modules[__name__]
    package = types.ModuleType("playwright")
    package.__path__, package.sync_api = [], here
    package.__spec__ = importlib.machinery.ModuleSpec("playwright", None, is_package=True)
    sys.modules.update({"playwright": package, "playwright.sync_api": here})
