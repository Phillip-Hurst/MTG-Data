# The Android app

A test app. It holds the whole tool and your formats' results, and runs them on the phone.

It can't fetch new results yet. Help test the app, on its first screen, finds out whether it could: it asks MTGO, mtgtop8,
Scryfall, MTGJSON and melee.gg for one event each, and says what they answered. Until then, new results come with a new version.
Your games is there and hasn't been tried on a phone.

## Build it

You need Python 3.13, a JDK (17 or newer), Gradle 8.13 or newer, and the Android SDK with `ANDROID_HOME` pointing at it.

```bash
python android/pack.py
```

That puts the tool and the results of every format you track in the app. For some of them, name each: `--format Standard`. Your
notes stay on your PC. Your results go in with the names you've corrected, so think before you pass the
app on. Your games and settings stay out too.

```bash
gradle -p android assembleDebug
```

The app is `android/app/build/outputs/apk/debug/app-debug.apk`. Raise `versionCode` in `app/build.gradle.kts` first, or a phone
that has the app already won't take it. Installed over an older one, it replaces the results and keeps the notes, runs, and deck
names made on the phone.

## How it works

- `phone.py` unpacks the tool and starts Matchup Lab's own server on 127.0.0.1. The pages are the ones a PC opens,
  with `phone.css` and `phone.js` on top (`on_a_phone` in `sim/lab_server.py`). `guide.html` is How to use the app.
- `home.html` is the first screen. `LabActivity` shows the pages, and does what a page can't in an app: copy, paste, save a file.
- Python runs inside the app, through [Chaquopy](https://chaquo.com/chaquopy/).
- An app can't start other programs, so the simulator plays on one core (`PHONE` in `core/paths.py`), and there's no Update data
  button.
- `melee.js` reads an event the way `melee_scraper.py` does, in a window you can see. The phone's browser goes by its own name.
