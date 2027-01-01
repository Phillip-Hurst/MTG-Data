"""Is this APK fit to publish? Run it on the file itself, before it goes on GitHub.

    python android/check_release.py android/app/build/outputs/apk/release/app-release-signed.apk

Test 5 went out as a debug build, with no licences in it, and nothing to say which commit it came from. Each of those is
a check here now. It needs ANDROID_HOME and a JDK, as the build does. When it's happy it says what to put in a release.
"""

import argparse
import glob
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GRADLE = "android/app/build.gradle.kts"
PACKAGE = "app.matchuplab"
# The key every version since test 6 is signed with (sign_release.py). A phone takes no update signed with another.
KEY = "75c636a2547188c83603b80b04816ef319339d1f5bf3fb627e10a2ed7faddf6c"
LICENCES_IN = "code/src/mtg_data/sim/lab_ui/licences.html"  # pack.py makes it, so it isn't in the commit
WANTED = (LICENCES_IN, "cards/forge/COPYING", "cards/forge/README.md", "cards/forge_cards.json.gz",
          "cards/mtgjson_AtomicCards.json.gz")  # fmt: skip


def git(*ask):
    done = subprocess.run(["git", "-C", ROOT, *ask], capture_output=True)
    return done.stdout if done.returncode == 0 else b""


def version(gradle):
    """(versionCode, versionName) in a build.gradle.kts, or (0, "")."""
    code, name = re.search(r"versionCode = (\d+)", gradle), re.search(r'versionName = "([^"]+)"', gradle)
    return int(code[1]) if code else 0, name[1] if name else ""


def built(apk):
    """(what Android's own tools say is in it, the fingerprint of the key it's signed with)."""
    tools = sorted(glob.glob(os.path.join(os.environ.get("ANDROID_HOME", ""), "build-tools", "*")))
    if not tools:
        sys.exit("ANDROID_HOME has no build-tools in it. Set it as for the build: see android/README.md.")
    java = os.path.join(os.environ["JAVA_HOME"], "bin", "java") if os.environ.get("JAVA_HOME") else "java"
    how = dict(capture_output=True, text=True, encoding="utf-8", errors="replace")
    about = subprocess.run([os.path.join(tools[-1], "aapt2"), "dump", "badging", apk], **how).stdout
    signer = [java, "-jar", os.path.join(tools[-1], "lib", "apksigner.jar"), "verify", "--print-certs", apk]
    key = re.search(r"certificate SHA-256 digest: (\w+)", subprocess.run(signer, **how).stdout)
    return about, key[1] if key else ""


def last_published():
    """The tag of the newest version that's out, and its versionCode."""
    tag = git("describe", "--tags", "--abbrev=0", "--match", "android-*", "HEAD").decode().strip()
    return tag, version(git("show", f"{tag}:{GRADLE}").decode())[0] if tag else 0


def problems(pack, about, key, head, changed, mine, last):
    """What's wrong, in words. pack: the lab.zip inside it. mine(path): a file as it is in the commit."""
    out, names = [], set(pack.namelist())
    code, name = version(mine(GRADLE).decode())
    said = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", about)
    if not said or said[1] != PACKAGE:
        out.append(f"It's {said[1] if said else 'not an app Android can read'}, not {PACKAGE}. Build it with -Ppublic.")
    elif (int(said[2]), said[3]) != (code, name):
        out.append(f"It's {said[3]} ({said[2]}), and the commit says {name} ({code}). Build it again.")
    if code <= last[1]:
        out.append(f"versionCode is {code}, and {last[0]} had {last[1]}. Raise it, or phones won't take this one.")
    if "application-debuggable" in about:
        out.append("It's a debug build. Build it with assembleRelease.")
    if key != KEY:
        out.append("It isn't signed with the key the others are, so nobody could install it over the one they have.")
    if changed:
        out.append("There are changes that aren't committed. Commit them, pack again, and build again.")
    made = json.loads(pack.read("pack.json"))
    at = made.get("commit") or "nobody knows what"
    if at != head:
        out.append(f"It was packed from {at}, and this is {head}. Pack and build it again.")
    theirs = sorted(n for n in names if n.startswith("data/"))
    if theirs or made.get("formats"):
        out.append(f"It has somebody's results in it: {', '.join(theirs[:3]) or ', '.join(made['formats'])}.")
    out += [f"{n} isn't in it." for n in WANTED if n not in names]

    def same(n):  # git may have given this PC Windows line ends
        return pack.read(n).replace(b"\r\n", b"\n") == mine(n[5:]).replace(b"\r\n", b"\n")

    other = [n for n in sorted(names) if n.startswith("code/") and n != LICENCES_IN and not same(n)]
    if other:
        out.append(f"{len(other)} of the tool's files aren't as they are in the commit: {', '.join(other[:3])}.")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("apk")
    apk = ap.parse_args(argv).apk
    with open(apk, "rb") as fh:
        whole = fh.read()
    pack = zipfile.ZipFile(io.BytesIO(zipfile.ZipFile(io.BytesIO(whole)).read("assets/lab.zip")))
    head = git("rev-parse", "--short=7", "HEAD").decode().strip()
    changed = bool(git("status", "--porcelain", "--untracked-files=no").strip())
    wrong = problems(pack, *built(apk), head, changed, lambda path: git("show", f"HEAD:{path}"), last_published())
    for w in wrong:
        print(f"  ! {w}")
    if wrong:
        print("Not fit to publish.")
        return 1
    _code, name = version(git("show", f"HEAD:{GRADLE}").decode())
    print(f"Fit to publish: {name}, from {head}, {len(whole):,} bytes.")
    print(f"Tag it android-{name.replace(' ', '-')} on that commit. For the release notes:")
    print(f"  SHA-256 of the APK: {hashlib.sha256(whole).hexdigest()}")
    print(f"  SHA-256 of the signing certificate: {KEY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
