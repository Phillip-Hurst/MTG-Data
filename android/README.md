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

### An app for anybody

```bash
python android/pack.py --public
cd android
./gradlew assembleRelease -Ppublic
cd ..
python android/sign_release.py
```

This one has no results in it, and nothing of yours: the tool as git has it, and the cards of all nine formats. It opens on the
list of formats, and the phone gathers the results for the ones you pick. A format takes its cards from the app, so the first
fill doesn't download them, unless a set or a ban has come since the app was packed. `-Ppublic` calls it Matchup Lab and gives it
an id of its own (`app.matchuplab`), so it goes beside your app.

It's `android/app/build/outputs/apk/release/app-release-signed.apk`. Forge's card scripts are in it, and they're GPL-3: their licence
and where they come from go along (`android/forge`). So do the licences of Python, Chaquopy and the libraries
(`android/licences`), on a page that How to use the app links to.

### Publish it

1. Raise `versionCode` and `versionName` in `app/build.gradle.kts`, say what's new in `CHANGELOG.md`, and get it into `main` with
   its checks green.
2. Pack, build and sign it from that commit, as above. A change that isn't committed shows in the app as "and changes".
3. `python android/check_release.py android/app/build/outputs/apk/release/app-release-signed.apk`. It turns away a debug build, one
   signed with another key, one whose version isn't higher than the last, one that isn't from the commit you're on, one with
   results in it, and one without its licences. When it's happy it prints the tag and the fingerprints for the release notes.
4. Install it over the last version on a phone, open it, and see that what was there still is.
5. Make the release on that commit, with that tag, and attach the APK. A tag stays where it was first put: a fix gets a new one.

### The key

Every version is signed with the same key, because a phone won't take an update signed with another one. `sign_release.py --new`
made it, in `matchup-lab-key` in the home folder. Its password is typed at each signing and kept nowhere. Keep the key out of
git, and a copy of it somewhere that isn't that computer: without the key and the password, nobody who has the app can ever
update it. Its certificate's SHA-256 is `75c636a2547188c83603b80b04816ef319339d1f5bf3fb627e10a2ed7faddf6c`, for anybody who wants to check a download with `apksigner verify --print-certs`.

Tests 5 and 5.1 were signed with an Android debug key. The change was made while nobody else had the app, and it's the one time
somebody had to take it off and install it again. Your own app, without `-Ppublic`, is still signed with `debug.keystore` in
`~/.android`, or in `ANDROID_USER_HOME` where that's set.

### Google's register of apps

Google means to have Android ask, from 2027 and wherever an app comes from, whether its developer has registered it. To register
`app.matchuplab`, the Android Developer Console shows a snippet to put in the app. Save it as
`app/src/main/assets/adi-registration.properties`, build and sign as above, and upload that APK to the console: being signed with
the key is the proof. An app that isn't registered still installs for somebody who has turned on Android's advanced flow for it.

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
  update waits 10 minutes for you to come back, then goes on without it. The screen stays on until that's done (`stayOn` in `phone.js`).
- Decklists are read from one open melee.gg page, four at a time (`build_refs_from_melee.py`), as on a PC. A list melee.gg didn't
  answer for is asked for again next update, and one it says isn't there is never asked for again.
- mtgo.com gives out blank pages some days, so the step stops after 12 minutes (`--minutes` in `fetch-mtgo-json`), or once two
  passes in a row over 20 pages or more have got next to nothing. It reads the newest first, and the next update takes up the rest.
- `fetch-cards` keeps the card file down to one format's cards. The whole one is more than a phone can open. Forge's card scripts
  come with the app, because fetching them takes git. It holds one copy, and each format's folder gets its own from that.
