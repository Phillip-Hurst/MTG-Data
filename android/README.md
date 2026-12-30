# The Android app

A test app, to find out what a phone can do before the real one gets built. It holds the whole tool and a format's results, and
runs them on the phone. It answers four things:

- Do the pages work, from results stored on the phone?
- Do MTGO, mtgtop8, Scryfall and MTGJSON answer a phone?
- Does melee.gg answer one?
- How fast does the simulator play?

Updating, downloads and Your games don't work in it yet.

## Build it

You need Python 3.13, a JDK (17 or newer), Gradle 8.13 or newer, and the Android SDK with `ANDROID_HOME` pointing at it.

```bash
python android/pack.py --format Standard --deck "my list.txt"
```

That puts the tool and your results in the app. Your results go in with the names you've corrected, so think before you pass the
app on. Your notes, games and settings stay out.

```bash
gradle -p android assembleDebug
```

The app is `android/app/build/outputs/apk/debug/app-debug.apk`.

## How it works

- `phone.py` unpacks the tool and starts Matchup Lab's own server on 127.0.0.1. The pages are the ones a PC opens.
- Python runs inside the app, through [Chaquopy](https://chaquo.com/chaquopy/).
- An app can't start other programs, so the simulator plays on one core (`PHONE` in `core/paths.py`), and Update data says it
  can't yet.
- `melee.js` reads an event the way `melee_scraper.py` does, in a window you can see. The phone's browser goes by its own name.
