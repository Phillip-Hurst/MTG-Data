# Working on the code

```bash
pip install -e ".[dev]"
```

```bash
python -m playwright install chromium
```

```bash
pytest
```

```bash
ruff check .
```

GitHub runs the tests on Linux and Windows, on Python 3.10 and 3.13. None of them go online or
need scraped data. A few read your own data if it's there, and skip if it isn't.

GitHub also builds the Android app when anything it carries changes. To build it yourself, see
[android/README.md](android/README.md): `cd android && ./gradlew assembleDebug`.

## Where things are

| | |
|---|---|
| `src/mtg_data/` | One folder per stage: `ingest`, `quality`, `classify`, `analyze`, `sim`, `review`. `core` is what they share |
| `src/mtg_data/sim/lab_ui/` | The pages. Plain HTML, CSS and JavaScript, with no build step |
| `android/` | The Android app: Kotlin around the same Python and pages, run inside it by Chaquopy |
| `config/` | Archetype names, bans, set dates, and the rules that ship |
| `skills/` | What Claude reads. Each one is a folder with a `SKILL.md` |
| `docs/architecture.md` | How the stages fit together, and why |
| `docs/data-quality.md` | Every data rule, with the test that holds it |

## House rules

- **One reader, one writer.** `analyze/pool.py` is the only thing that counts results, and
  `combine-events` is the only thing that writes the combined files. If you need a number, ask the pool.
- **Say what you did.** A command that did nothing has to say so and exit with an error. Every data bug
  this project's had looked like a clean run.
- **Test the fault first.** A fix comes with a test that fails without it.
- **No new dependencies** for the tool itself. Playwright drives the browser for scraping, and
  everything else is Python's standard library.

## Changing a page

`ui.js` loads first and has what the pages share: `h` makes an element, `api` asks the server, `toast`
says something, `onDay` writes a date. Every page also loads `app.css`, so a class name in there applies
to all of them. Start a page's own style with that page's container, like `.between .rail`.

`tests/test_pages.py` opens every page at three widths and checks for script errors, anything off the
side of the screen, controls without a name, and tabs that don't follow the arrow keys. You can run the
same checks on your own data, with Matchup Lab open and Node's Playwright installed:

```bash
node tests/pages.js http://127.0.0.1:8765 playwright
```

## Releasing

Work in progress keeps the version that's already out. Pick one number when it's ready, and put it in
`src/mtg_data/__init__.py`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and the
top of `CHANGELOG.md`. `python scripts/build_plugin.py` builds the plugin.

`main` only takes a commit that has passed every check, so open a pull request and let them run. Once it's in, tag that
commit `v4.4.0` (the number with a v) and make a GitHub release from the tag, with its part of the changelog and the plugin
attached. A tag stays where it was first put: a fix gets a number of its own. The Android app has versions and tags of its
own (`android-test-5.1`), and [its README](android/README.md) has the steps.
