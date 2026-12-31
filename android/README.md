# The Android app

A test app. It holds the whole tool and your formats' results, runs them on the phone, and fetches new ones: Update, and adding a
format, do what they do on a PC. Send a report, on its first screen, says how the last update went. Your games is there and hasn't
been tried on a phone.

## Build it

You need Python 3.13, a JDK (17 or newer), and the Android SDK with `ANDROID_HOME` pointing at it. Android Studio installs the
last two. Gradle comes with the repo: `gradlew` fetches the version the app is built with the first time it runs.

```bash
python android/pack.py
```

That puts the tool and the results of every format you track in the app. For some of them, name each: `--format Standard`. Your
notes stay on your PC. Your results go in with the names you've corrected, so think before you pass the
app on. Your games and settings stay out too.

```bash
cd android
./gradlew assembleDebug      # Windows: gradlew.bat assembleDebug
```

The app is `android/app/build/outputs/apk/debug/app-debug.apk`. With the phone plugged in and USB debugging on,
`./gradlew installDebug` puts it there. Otherwise copy the file to the phone and open it. Raise `versionCode` in `app/build.gradle.kts` first, or a phone
that has the app already won't take it. Installed over an older one, it keeps the notes, runs, formats, and deck names made on
the phone, and the phone's own results where it has read them since the app was packed.

That's a phone's app. The emulator on a PC needs `-Pemulator` on the end, which adds 15 MB.

## How it works

- `phone.py` unpacks the tool and starts Matchup Lab's own server on 127.0.0.1. The pages are the ones a PC opens,
  with `phone.css` and `phone.js` on top (`on_a_phone` in `sim/lab_server.py`). `guide.html` is How to use the app.
- `home.html` is the first screen. `LabActivity` shows the pages, and does what a page can't in an app: copy, paste, save a file.
- Python runs inside the app, through [Chaquopy](https://chaquo.com/chaquopy/).
- An app can't start other programs (`PHONE` in `core/paths.py`), so `core/commands.py` runs each step of an update inside the
  app, and the simulator's games are played by processes of the app's own.
- A run's games go on in three processes, one core each (`SimService.kt`, and `simulate` in `phone.py`). They keep playing when
  you leave the app, with a notification while they do. They share the chunks through files (`Away` and `share` in
  `sim/matchup_lab.py`): each claims one nobody's playing, so a process Android stops mid-chunk loses that chunk and no more, and
  the server follows them as the chunks land. If Android closes the server's process meanwhile, it picks the run up again when
  you open the app.
- An update is `refresh.py` in a process of its own (`UpdateService.kt`, and `update` in `phone.py`). It goes on when you leave
  the app, and Android gets its memory back when it's done. The pages follow it through `refresh_run.json`, as they do on a PC.
- `melee_scraper.py` reads melee.gg, as on a PC. `window.py` stands in for Playwright, and works a window of the app's own
  (`MeleeActivity.kt`, with `page.js` in the page). What's on screen is how far the reading has got, from `core/progress.py`:
  "Reading decklists, 37%, 152 of 412". The page is behind that, and comes out only if melee.gg asks whether you're a person, so
  you can answer it. The phone's browser goes by its own name. Android only opens that window while the app is on screen, so an
  update waits 10 minutes for you to come back, then goes on without it.
- Decklists are read from one open melee.gg page, four at a time (`build_refs_from_melee.py`), as on a PC. A list melee.gg didn't
  answer for is asked for again next update, and one it says isn't there is never asked for again.
- mtgo.com gives out blank pages some days, so each go at it stops after 12 minutes (`--minutes` in `fetch-mtgo-json`). It reads
  the newest first, and the next update takes up the rest.
- `fetch-cards` keeps the card file down to one format's cards. The whole one is more than a phone can open. Forge's card scripts
  come with the app, because fetching them takes git. It holds one copy, and each format's folder gets its own from that.
