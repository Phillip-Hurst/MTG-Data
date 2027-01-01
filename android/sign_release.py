"""The key the published app is signed with: make it once, then sign each release with it.

    python android/sign_release.py --new      make the key. It asks for a new password, twice
    python android/sign_release.py            sign the release Gradle just built. It asks for the password

Run it in a terminal of your own. It shows a * for each character, hands the password to Java's or Android's tool, and
keeps it nowhere: not in a file, not in Gradle's settings, not in a log. Whoever has the key and the password can send
an update to everybody who has the app, and if either is lost nobody can. So the key stays out of git, and wants a copy
that isn't on this computer.

It's matchup-lab-release.p12 in the folder matchup-lab-key in your home folder, or wherever MATCHUP_LAB_KEY says.
"""

import argparse
import getpass
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILT = os.path.join(HERE, "app", "build", "outputs", "apk", "release", "app-release-unsigned.apk")
HOME = os.path.join(os.path.expanduser("~"), "matchup-lab-key")
KEY = os.environ.get("MATCHUP_LAB_KEY") or os.path.join(HOME, "matchup-lab-release.p12")
ALIAS = "matchup-lab"


def java(name):
    home = os.environ.get("JAVA_HOME")
    return os.path.join(home, "bin", name) if home else name


def tools():
    """The newest build-tools folder of the Android SDK."""
    found = sorted(glob.glob(os.path.join(os.environ.get("ANDROID_HOME", ""), "build-tools", "*")))
    if not found:
        sys.exit("ANDROID_HOME has no build-tools in it. Set it as for the build: see android/README.md.")
    return found[-1]


def signer(*ask):
    return [java("java"), "-jar", os.path.join(tools(), "lib", "apksigner.jar"), *ask]


def typed(ask):
    """What's typed or pasted, with a * for each character. Java's own prompt shows nothing, which looks stuck."""
    try:
        import msvcrt
    except ImportError:
        return getpass.getpass(ask)
    print(ask, end="", flush=True)
    got = ""
    while True:
        c = msvcrt.getwch()
        if c in "\r\n":
            print()
            return got
        if c == "\x03":
            print()
            raise KeyboardInterrupt
        if c == "\b":
            if got:
                got = got[:-1]
                print("\b \b", end="", flush=True)
        elif c in "\x00\xe0":  # an arrow or a function key, and the next is which
            msvcrt.getwch()
        elif c.isprintable():
            got += c
            print("*", end="", flush=True)


def chosen():
    while True:
        one = typed("New password: ")
        if len(one) < 8 or not one.isascii():
            print("  At least 8 characters, in plain letters, numbers and signs. Java can't be trusted with others.\n")
        elif typed("The same again: ") != one:
            print("  Those two aren't the same. From the top:\n")
        else:
            return one


def run(ask, password, **how):
    """Run a tool with the password in its own surroundings, where a list of what's running doesn't show it."""
    return subprocess.run(ask, env=dict(os.environ, MATCHUP_LAB_PASSWORD=password), **how)


def new():
    if os.path.exists(KEY):
        sys.exit(f"There's a key already: {KEY}. Another one can't update an app that was signed with it, so it stays.")
    os.makedirs(os.path.dirname(KEY), exist_ok=True)
    print("Pick a password for the key. Nobody can get it back for you, so put it in your password manager first.")
    print("You can paste it here. Each character shows as a *.\n")
    password = chosen()
    asks = ["-storepass:env", "MATCHUP_LAB_PASSWORD"]
    how = ["-storetype", "PKCS12", "-keyalg", "RSA", "-keysize", "4096", "-validity", "10950"]  # 30 years
    who = ["-dname", "CN=Matchup Lab"]  # anybody can read this off the app
    made = run([java("keytool"), "-genkeypair", "-keystore", KEY, "-alias", ALIAS, *how, *who, *asks], password)
    if made.returncode or not os.path.exists(KEY):
        sys.exit("No key was made.")
    print(f"\nThe key is {KEY}. Copy it somewhere that isn't this computer.")
    listed = [java("keytool"), "-list", "-v", "-keystore", KEY, "-alias", ALIAS, *asks]
    key = re.search(r"SHA256: ([0-9A-F:]+)", run(listed, password, capture_output=True, text=True).stdout)
    print(f"Its certificate's SHA-256, which is public: {key[1].replace(':', '').lower() if key else 'not read'}")
    return 0


def sign(apk):
    if not os.path.exists(KEY):
        sys.exit(f"There's no key at {KEY}. Make one with --new, or say where it is in MATCHUP_LAB_KEY.")
    if not os.path.exists(apk):
        sys.exit(f"There's no {apk}. Build it first: ./gradlew assembleRelease -Ppublic")
    out = re.sub(r"(-unsigned)?\.apk$", "-signed.apk", apk)
    which = ["--ks", KEY, "--ks-key-alias", ALIAS, "--ks-pass", "env:MATCHUP_LAB_PASSWORD"]
    ask = signer("sign", *which, "--v1-signing-enabled", "false", "--out", out, apk)
    if run(ask, typed("The key's password: ")).returncode:
        sys.exit("It isn't signed. A wrong password is the usual reason.")
    said = subprocess.run(signer("verify", "--print-certs", out), capture_output=True, text=True).stdout
    key = re.search(r"certificate SHA-256 digest: (\w+)", said)
    print(f"\nSigned: {out}")
    print(f"By the key with this SHA-256: {key[1] if key else 'none'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("apk", nargs="?", default=BUILT, help="default: what Gradle built")
    ap.add_argument("--new", action="store_true", help="make the key")
    a = ap.parse_args(argv)
    return new() if a.new else sign(a.apk)


if __name__ == "__main__":
    sys.exit(main())
