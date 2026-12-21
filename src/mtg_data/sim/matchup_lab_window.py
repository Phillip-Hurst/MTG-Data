"""
The matchup-lab window (tkinter, part of the Python install on Windows and macOS).

1. Format: the two-player formats with scraped lists on disk.
2. Your list: open a text export or paste one; it's checked for legality.
3. Matchups: the full meta (top N by share) or the ones you pick.
4. Run: games per matchup, playstyle, optional swaps. Progress shows as chunks finish; Stop keeps what's
   played, and Run again with the same settings resumes.

The games run in worker processes (matchup_lab.run); this thread only draws. Loading and running happen on a
background thread that reports through a queue the window polls.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from mtg_data import __version__
from mtg_data.sim import matchup_lab as lab

SETTINGS = os.path.join(os.path.expanduser("~"), ".mtg-data", "lab_settings.json")


def _open(path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # a file the lab just wrote
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _fmt_secs(s):
    s = int(s)
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


class App(tk.Tk):
    def __init__(s):
        super().__init__()
        s.title(f"Matchup Lab - mtg-data {__version__}")
        s.geometry("1180x820")
        s.minsize(980, 680)
        s.q = queue.Queue()
        s.busy = False
        s.stop = None
        s.fd = None
        s.formats = {}
        s.loaded = {}
        s.report = None
        s.deck_name = "deck"
        s._build()
        s._restore()
        s.after(100, s._poll)
        s._bg(s._find_formats)

    # ------------------------------------------------------------------ layout
    def _build(s):
        pad = dict(padx=8, pady=4)
        s.columnconfigure(0, weight=2, uniform="c")
        s.columnconfigure(1, weight=3, uniform="c")
        s.rowconfigure(0, weight=1)
        left = ttk.Frame(s)
        left.grid(row=0, column=0, sticky="nsew", **pad)
        right = ttk.Frame(s)
        right.grid(row=0, column=1, sticky="nsew", **pad)
        left.columnconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        f1 = ttk.LabelFrame(left, text="1. Format")
        f1.grid(row=0, column=0, sticky="ew", pady=4)
        f1.columnconfigure(0, weight=1)
        s.fmt = tk.StringVar()
        s.fmt_box = ttk.Combobox(f1, textvariable=s.fmt, state="readonly")
        s.fmt_box.grid(row=0, column=0, sticky="ew", **pad)
        s.fmt_box.bind("<<ComboboxSelected>>", lambda e: s._load_format())
        s.fmt_status = ttk.Label(f1, text="Looking for formats with data...", foreground="#555", wraplength=420)
        s.fmt_status.grid(row=1, column=0, sticky="w", **pad)
        s.pool_file = None
        s.pool_label = ttk.Label(f1, text="Opponents: scraped lists since the era start", foreground="#555")
        s.pool_label.grid(row=2, column=0, sticky="w", **pad)
        src = ttk.Frame(f1)
        src.grid(row=3, column=0, sticky="ew", **pad)
        ttk.Button(src, text="Use a pool file...", command=s._pick_pool).pack(side="left")
        ttk.Button(src, text="Use the scrapes", command=lambda: s._set_pool(None)).pack(side="left", padx=4)

        f2 = ttk.LabelFrame(left, text="2. Your list")
        f2.grid(row=1, column=0, sticky="nsew", pady=4)
        left.rowconfigure(1, weight=1)
        f2.columnconfigure(0, weight=1)
        f2.rowconfigure(1, weight=1)
        bar = ttk.Frame(f2)
        bar.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Button(bar, text="Open file...", command=s._open_deck).pack(side="left")
        ttk.Button(bar, text="Paste", command=s._paste).pack(side="left", padx=4)
        ttk.Button(bar, text="Check", command=s._check_deck).pack(side="left")
        s.deck_text = tk.Text(f2, height=14, wrap="none", font=("Consolas", 9))
        s.deck_text.grid(row=1, column=0, sticky="nsew", padx=(8, 0))
        dsb = ttk.Scrollbar(f2, orient="vertical", command=s.deck_text.yview)
        dsb.grid(row=1, column=1, sticky="ns", padx=(0, 8))
        s.deck_text.config(yscrollcommand=dsb.set)
        s.deck_status = ttk.Label(f2, text="Paste a Moxfield, MTGO or Arena export, or open one.", wraplength=420)
        s.deck_status.grid(row=2, column=0, sticky="w", **pad)

        f4 = ttk.LabelFrame(left, text="4. Run")
        f4.grid(row=2, column=0, sticky="ew", pady=4)
        for c in (1, 3):
            f4.columnconfigure(c, weight=1)
        ttk.Label(f4, text="Games per matchup").grid(row=0, column=0, sticky="w", **pad)
        s.games = tk.IntVar(value=1000)
        ttk.Spinbox(f4, from_=100, to=50000, increment=500, textvariable=s.games, width=8).grid(
            row=0, column=1, sticky="w", **pad
        )
        ttk.Label(f4, text="Playstyle").grid(row=0, column=2, sticky="w", **pad)
        s.policy = tk.StringVar(value="greedy")
        ttk.Combobox(f4, textvariable=s.policy, values=lab.POLICIES, state="readonly", width=8).grid(
            row=0, column=3, sticky="w", **pad
        )
        ttk.Label(f4, text="Turns each").grid(row=1, column=0, sticky="w", **pad)
        s.turns = tk.IntVar(value=10)
        ttk.Spinbox(f4, from_=4, to=20, textvariable=s.turns, width=8).grid(row=1, column=1, sticky="w", **pad)
        ttk.Label(f4, text="Cores").grid(row=1, column=2, sticky="w", **pad)
        s.workers = tk.IntVar(value=max(1, (os.cpu_count() or 2) - 1))
        ttk.Spinbox(f4, from_=1, to=os.cpu_count() or 2, textvariable=s.workers, width=8).grid(
            row=1, column=3, sticky="w", **pad
        )
        ttk.Label(f4, text="Swaps to test, one per line:  OUT -> IN  (optional)").grid(
            row=2, column=0, columnspan=4, sticky="w", **pad
        )
        s.swaps = tk.Text(f4, height=3, font=("Consolas", 9))
        s.swaps.grid(row=3, column=0, columnspan=4, sticky="ew", padx=8)
        runbar = ttk.Frame(f4)
        runbar.grid(row=4, column=0, columnspan=4, sticky="ew", **pad)
        s.run_btn = ttk.Button(runbar, text="Run", command=s._run)
        s.run_btn.pack(side="left")
        s.stop_btn = ttk.Button(runbar, text="Stop", command=s._stop, state="disabled")
        s.stop_btn.pack(side="left", padx=4)
        s.bar = ttk.Progressbar(f4, mode="determinate")
        s.bar.grid(row=5, column=0, columnspan=4, sticky="ew", padx=8)
        s.run_status = ttk.Label(f4, text="", foreground="#555", wraplength=420)
        s.run_status.grid(row=6, column=0, columnspan=4, sticky="w", **pad)

        f3 = ttk.LabelFrame(right, text="3. Matchups")
        f3.grid(row=0, column=0, sticky="nsew", pady=4)
        right.rowconfigure(0, weight=1)
        f3.columnconfigure(0, weight=1)
        f3.rowconfigure(1, weight=1)
        top = ttk.Frame(f3)
        top.grid(row=0, column=0, sticky="ew", **pad)
        s.mode = tk.StringVar(value="meta")
        ttk.Radiobutton(top, text="Full meta: top", variable=s.mode, value="meta").pack(side="left")
        s.top = tk.IntVar(value=10)
        ttk.Spinbox(top, from_=1, to=30, textvariable=s.top, width=4).pack(side="left", padx=4)
        ttk.Radiobutton(top, text="The matchups selected below", variable=s.mode, value="pick").pack(
            side="left", padx=12
        )
        ttk.Button(top, text="Clear", command=lambda: s.opp_tree.selection_remove(s.opp_tree.selection())).pack(
            side="right"
        )
        s.opp_tree = ttk.Treeview(f3, columns=("share", "lists"), selectmode="extended", height=10)
        s.opp_tree.heading("#0", text="Deck")
        s.opp_tree.heading("share", text="Share")
        s.opp_tree.heading("lists", text="Lists")
        s.opp_tree.column("#0", width=360)
        s.opp_tree.column("share", width=70, anchor="e")
        s.opp_tree.column("lists", width=60, anchor="e")
        s.opp_tree.grid(row=1, column=0, sticky="nsew", padx=8)
        s.opp_tree.bind("<<TreeviewSelect>>", lambda e: s.opp_tree.selection() and s.mode.set("pick"))
        ttk.Label(f3, text="Ctrl-click or Shift-click to pick several.", foreground="#555").grid(
            row=2, column=0, sticky="w", **pad
        )

        f5 = ttk.LabelFrame(right, text="Results")
        f5.grid(row=1, column=0, sticky="nsew", pady=4)
        right.rowconfigure(1, weight=1)
        f5.columnconfigure(0, weight=1)
        f5.rowconfigure(0, weight=1)
        s.res_tree = ttk.Treeview(f5, show="headings", height=12)
        s.res_tree.grid(row=0, column=0, sticky="nsew", padx=8, pady=(4, 0))
        xsb = ttk.Scrollbar(f5, orient="horizontal", command=s.res_tree.xview)
        xsb.grid(row=1, column=0, sticky="ew", padx=8)
        s.res_tree.config(xscrollcommand=xsb.set)
        s.legend = ttk.Label(f5, text="", wraplength=640)
        s.legend.grid(row=2, column=0, sticky="w", **pad)
        rb = ttk.Frame(f5)
        rb.grid(row=3, column=0, sticky="ew", **pad)
        s.open_btn = ttk.Button(rb, text="Open report", command=lambda: s.report and _open(s.report), state="disabled")
        s.open_btn.pack(side="left")
        s.folder_btn = ttk.Button(
            rb, text="Open folder", command=lambda: s.report and _open(os.path.dirname(s.report)), state="disabled"
        )
        s.folder_btn.pack(side="left", padx=4)
        ttk.Label(
            f5,
            text="Game 1 only; opposing combo kills aren't modelled. Compare variants: don't read win rates as "
            "predictions.",
            foreground="#555",
            wraplength=640,
        ).grid(row=4, column=0, sticky="w", **pad)

    # ------------------------------------------------------------------ settings
    def _restore(s):
        try:
            with open(SETTINGS, encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            return
        s.games.set(st.get("games", 1000))
        s.policy.set(st.get("policy", "greedy"))
        s.turns.set(st.get("turns", 10))
        s.top.set(st.get("top", 10))
        s.deck_text.insert("1.0", st.get("deck", ""))
        s.swaps.insert("1.0", st.get("swaps", ""))
        s.deck_name = st.get("deck_name", "deck")
        s._want_fmt = st.get("format")

    def _save(s):
        st = dict(
            format=s.fmt.get(), games=s.games.get(), policy=s.policy.get(), turns=s.turns.get(), top=s.top.get(),
            deck=s.deck_text.get("1.0", "end").strip(), swaps=s.swaps.get("1.0", "end").strip(),
            deck_name=s.deck_name,
        )  # fmt: skip
        try:
            os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
            with open(SETTINGS, "w", encoding="utf-8") as fh:
                json.dump(st, fh, indent=1)
        except OSError:
            pass

    # ------------------------------------------------------------------ background work
    def _bg(s, fn, *args):
        def go():
            try:
                fn(*args)
            except lab.LabError as e:
                s.q.put(("error", str(e), e.problems))
            except Exception as e:  # shown in the window rather than lost on a console nobody watches
                s.q.put(("error", f"{type(e).__name__}: {e}", []))
            finally:
                s.q.put(("idle",))

        s.busy = True
        threading.Thread(target=go, daemon=True).start()

    def _poll(s):
        try:
            while True:
                s._handle(s.q.get_nowait())
        except queue.Empty:
            pass
        s.after(150, s._poll)

    def _handle(s, msg):
        kind = msg[0]
        if kind == "formats":
            s.formats = dict(msg[1])
            s.fmt_box["values"] = list(s.formats)
            if not s.formats:
                s.fmt_status.config(text="No formats with scraped lists. Run a format's scrape first.")
                return
            want = getattr(s, "_want_fmt", None)
            s.fmt.set(want if want in s.formats else next(iter(s.formats)))
            s.after(50, s._load_format)
        elif kind == "status":
            getattr(s, msg[1]).config(text=msg[2], foreground=msg[3] if len(msg) > 3 else "#555")
        elif kind == "format":
            s.fd = msg[1]
            s._fill_opps()
            s.fmt_status.config(
                text=f"{s.fd.report['lists_read']} lists"
                + (f" since {s.fd.since}" if s.fd.since else "")
                + "; "
                f"{len(s.fd.pools)} decks with {s.fd.min_lists}+ lists",
                foreground="#555",
            )
            if s.deck_text.get("1.0", "end").strip():
                s._check_deck()
        elif kind == "progress":
            done, total, t0 = msg[1], msg[2], msg[3]
            s.bar.config(maximum=max(1, total), value=done)
            el = time.time() - t0
            played = done - msg[4]
            left = (total - done) * el / played if played else None
            s.run_status.config(
                text=f"{done:,} / {total:,} games  ·  {_fmt_secs(el)}"
                + (f"  ·  about {_fmt_secs(left)} left" if left is not None and done < total else "")
                + (f"  ·  {msg[4]:,} from a saved run" if msg[4] else ""),
                foreground="#555",
            )
        elif kind == "results":
            s._show_results(*msg[1:])
        elif kind == "error":
            text = msg[1] + ("".join(f"\n  - {p}" for p in msg[2]) if msg[2] else "")
            messagebox.showerror("Matchup Lab", text)
            s.run_status.config(text=msg[1], foreground="#b00020")
        elif kind == "idle":
            s.busy = False
            s.run_btn.config(state="normal")
            s.stop_btn.config(state="disabled")

    # ------------------------------------------------------------------ steps
    def _find_formats(s):
        s.q.put(("formats", lab.available_formats()))

    def _pick_pool(s):
        path = filedialog.askopenfilename(title="Opponent pool", filetypes=[("JSON", "*.json"), ("All", "*.*")])
        if path:
            s._set_pool(path)

    def _set_pool(s, path):
        s.pool_file = path
        s.pool_label.config(
            text=f"Opponents: {os.path.basename(path)}" if path else "Opponents: scraped lists since the era start"
        )
        s._load_format()

    def _load_format(s):
        name = s.fmt.get()
        if not name:
            return
        key = (name, s.pool_file)
        if key in s.loaded:
            s.q.put(("format", s.loaded[key]))
            return
        s.fmt_status.config(text=f"Loading {name}: card data, Forge scripts and opponents' lists...")
        s.opp_tree.delete(*s.opp_tree.get_children())

        def load():
            fd = lab.FormatData(
                name, top=30, pool_file=s.pool_file, log=lambda m: s.q.put(("status", "fmt_status", m))
            )
            s.loaded[key] = fd
            s.q.put(("format", fd))

        s._bg(load)

    def _fill_opps(s):
        s.opp_tree.delete(*s.opp_tree.get_children())
        for k, p in s.fd.pools.items():
            s.opp_tree.insert("", "end", iid=k, text=k, values=(f"{p['share']}%", p["count"]))

    def _open_deck(s):
        path = filedialog.askopenfilename(title="Your list", filetypes=[("Text exports", "*.txt"), ("All", "*.*")])
        if not path:
            return
        with open(path, encoding="utf-8") as fh:
            s.deck_text.delete("1.0", "end")
            s.deck_text.insert("1.0", fh.read())
        s.deck_name = os.path.splitext(os.path.basename(path))[0]
        s._check_deck()

    def _paste(s):
        try:
            text = s.clipboard_get()
        except tk.TclError:
            return
        s.deck_text.delete("1.0", "end")
        s.deck_text.insert("1.0", text)
        s.deck_name = "pasted list"
        s._check_deck()

    def _deck(s, quiet=False):
        if s.fd is None:
            s.deck_status.config(text="Pick a format first (still loading?).", foreground="#b00020")
            return None
        try:
            d = s.fd.deck(s.deck_text.get("1.0", "end"))
        except lab.LabError as e:
            s.deck_status.config(
                text=str(e) + "".join(f"\n  - {p}" for p in e.problems[:8]), foreground="#b00020"
            )
            return None
        cmd = f"{d['commanders'][0]} + " if d["commanders"] else ""
        side = f"; {d['side']} sideboard cards ignored (game 1 only)" if d["side"] else ""
        s.deck_status.config(text=f"Legal: {cmd}{d['size'] - len(d['commanders'])} cards{side}", foreground="#1b7f3b")
        if d["commanders"] and s.deck_name in ("deck", "pasted list"):
            s.deck_name = d["commanders"][0].split(",")[0]
        return d

    def _check_deck(s):
        s._deck()

    def _run(s):
        if s.busy:
            return
        deck = s._deck()
        if deck is None:
            return
        try:
            swaps = [x for x in s.swaps.get("1.0", "end").splitlines() if x.strip()]
            variants = s.fd.variants(deck, swaps)
            if s.mode.get() == "pick":
                opps = [k for k in s.fd.pools if k in s.opp_tree.selection()]
                if not opps:
                    raise lab.LabError("pick at least one matchup, or choose the full meta")
            else:
                opps = list(s.fd.pools)[: max(1, s.top.get())]
            games = max(1, int(s.games.get()))
            state = s.fd.state(deck, variants, opps, s.policy.get(), int(s.turns.get()))
        except (lab.LabError, tk.TclError, ValueError) as e:
            messagebox.showerror("Matchup Lab", str(e) + "".join(f"\n  - {p}" for p in getattr(e, "problems", [])))
            return
        s._save()
        s.stop = threading.Event()
        s.run_btn.config(state="disabled")
        s.stop_btn.config(state="normal")
        s.open_btn.config(state="disabled")
        s.folder_btn.config(state="disabled")
        s.res_tree.delete(*s.res_tree.get_children())
        fd, name, workers, stop = s.fd, s.deck_name, int(s.workers.get()), s.stop
        t0 = time.time()
        first = {}

        def progress(done, total, v, o):
            first.setdefault("resumed", done)
            s.q.put(("progress", done, total, t0, first["resumed"]))

        def go():
            out = lab.run(state, games, workers=workers, on_progress=progress, stop=stop)
            mpath, _j = lab.write_report(fd, state, name, games, out)
            s.q.put(("results", state, out, mpath, time.time() - t0))

        s._bg(go)

    def _stop(s):
        if s.stop is not None:
            s.stop.set()
            s.stop_btn.config(state="disabled")
            s.run_status.config(text="Stopping: the chunks already being played finish first...")

    def _show_results(s, state, out, mpath, secs):
        s.report = mpath
        s.open_btn.config(state="normal")
        s.folder_btn.config(state="normal")
        res, shares = out["results"], state["shares"]
        base = res.get("as is", {})
        others = [v for v in state["order"] if v != "as is" and res.get(v)]
        cols = ["opp", "share", "games", "win", "loss", "open"] + [f"d{i}" for i in range(len(others))]
        heads = ["Opponent", "Share", "Games", "Win", "Loss", "Open"] + [f"Swap {i + 1}" for i in range(len(others))]
        s.res_tree.config(columns=cols)
        for c, h in zip(cols, heads, strict=True):
            s.res_tree.heading(c, text=h)
            w = 200 if c == "opp" else (70 if c.startswith("d") else 60)
            s.res_tree.column(c, width=w, minwidth=w, stretch=c == "opp", anchor="w" if c == "opp" else "e")
        s.legend.config(
            text="  ".join(f"Swap {i + 1}: {v}." for i, v in enumerate(others))
            + ("  Each is its change in our win %, points, against the list as is." if others else "")
        )
        W, L = lab.WIN, lab.LOSS
        if base:
            fw, fl = lab.field(base, shares, W), lab.field(base, shares, L)
            row = ["Field (weighted)", "100%", "", f"{fw}%", f"{fl}%", f"{round(100 - fw - fl, 1)}%"]
            row += [
                f"{lab.field(res[v], shares, W) - fw:+.2f}"
                if all(res[v].get(o, {}).get("games") == r["games"] for o, r in base.items())
                else "uneven"
                for v in others
            ]
            s.res_tree.insert("", "end", values=row, tags=("field",))
        for o, r in sorted(base.items(), key=lambda kv: kv[1][W]):
            row = [o, f"{shares[o]}%", r["games"], f"{r[W]}%", f"{r[L]}%", f"{round(100 - r[W] - r[L], 1)}%"]
            row += [
                f"{res[v][o][W] - r[W]:+.1f}" if res[v].get(o, {}).get("games") == r["games"] else "" for v in others
            ]
            s.res_tree.insert("", "end", values=row)
        s.res_tree.tag_configure("field", font=("Segoe UI", 9, "bold"))
        played = out["games_played"]
        s.run_status.config(
            text=("Done" if out["complete"] else "Stopped")
            + f": {played:,} games played in {_fmt_secs(secs)}"
            + (f", {out['resumed']:,} reused from a saved run" if out["resumed"] else "")
            + f". Report: {os.path.basename(mpath)}",
            foreground="#1b7f3b" if out["complete"] else "#b06000",
        )


def show():
    App().mainloop()
    return 0
