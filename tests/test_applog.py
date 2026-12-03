"""The error log (1.13.0, ported from Universal Music Player 2.6, item 12 of its
docs/player-spec.md): realhires/applog.py writes one file per day into logs/ in the data
folder, removes the oldest after 14 days or above 20 MB, hides keys and tokens, and the
failures of the scan, Fix and LRCLIB are written with their whole text; the CLI's
--log FILE (Python and Rust write the same entries); and in the Tk app Help → Show Log…
(the window that follows the log, its level filter, Copy, Open Log Folder, Close and Esc)
and Help → Copy Diagnostic Information, headless.  The Rust core is checked against
Python's answers by rust/crates/core/tests/applog_vectors.rs (python_applog.json) and
applog_failures.rs; the Rust app's test is
`app::tests::help_show_log_and_copy_diagnostic_information`."""

import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from realhires import applog

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
# FFmpeg names its objects by their address: "@ 0x55d0..." on Linux, "@ 000001ff..." on Windows
ADDRESSES = re.compile(r"@ (?:0x)?[0-9a-fA-F]+\]")


@pytest.fixture
def logs(tmp_path):
    """The log written to tmp_path/logs for the test (nothing is written otherwise)."""
    where = str(tmp_path / "logs")
    applog.use_folder(where)
    yield where
    applog.stop()


def entries(where):
    return applog.read_entries(where, 10_000)


def junk(folder, name="broken.flac"):
    path = Path(folder) / name
    path.write_bytes(b"fLaC" + bytes(range(256)) * 40)
    return str(path)


def rust_cli():
    path = os.environ.get("REALHIRES_RUST_CLI") or os.path.join(
        ROOT, "rust", "target", "release", "realhires" + (".exe" if os.name == "nt" else ""))
    return path if os.path.isfile(path) else None


# ------------------------------------------------------------------ the format ---
def test_rust_vectors_hold_pythons_answers(tmp_path):
    out = tmp_path / "applog.json"
    subprocess.run([sys.executable, os.path.join(ROOT, "rust", "tools", "gen_applog_vectors.py"), str(out)],
                   check=True, capture_output=True)
    committed = os.path.join(ROOT, "rust", "crates", "core", "tests", "python_applog.json")
    with open(out, encoding="utf-8") as a, open(committed, encoding="utf-8") as b:
        assert json.load(a) == json.load(b), "run rust/tools/gen_applog_vectors.py"


def test_the_format_is_universal_music_players():
    # the same lines as Universal Music Player 2.6 writes, so either program reads the other's log
    assert applog.format_entry("2026-12-02 23:46:43.123", "ERROR", "scan", "a\nb") == \
        "2026-12-02 23:46:43.123 ERROR   scan: a\n    b\n"
    assert (applog.KEEP_DAYS, applog.MAX_TOTAL_BYTES, applog.LOGS_ENV) == (14, 20 * 1024 * 1024, "REALHIRES_LOGS")
    assert applog.FILTERS == ("Errors", "Warnings", "Everything")
    assert applog.app_line("1.13.0", "Rust version") == "Real-Hi-Res 1.13.0 (Rust version)"


def test_an_entry_is_written_and_read_back_whole(logs):
    when = datetime.datetime(2026, 12, 2, 23, 46, 43, 123999)
    text = "first line\r\nsecond line\n\n    indented\tline\nlast"
    path = applog.log(applog.ERROR, "Fix It", text, now=when)
    assert path == os.path.join(logs, "2026-12-02.log")
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    assert raw == ("2026-12-02 23:46:43.123 ERROR   fix-it: first line\n    second line\n    \n"
                   "        indented\tline\n    last\n")
    (e,) = applog.parse(raw)
    assert (e.time, e.level, e.source) == ("2026-12-02 23:46:43.123", "ERROR", "fix-it")
    assert e.message == "first line\nsecond line\n\n    indented\tline\nlast", "the whole text comes back"
    assert e.text() + "\n" == raw
    # an unknown level is INFO; a text far too long keeps its start and its end
    applog.log("DEBUG", "x", "y" * 70_000 + "END", now=when)
    last = entries(logs)[-1]
    assert last.level == "INFO" and last.message.endswith("END") and "characters left out" in last.message


def test_keys_tokens_and_the_authorization_header_are_never_written(logs):
    # (built here, so secret scanners do not take the test's made-up values for real ones)
    pw, key, bearer, cookie, tok, word = (x + "9" for x in ("pw", "K12", "T45", "S78", "T00", "P11"))
    applog.error("lyrics", f"GET https://user:{pw}@lrclib.net/api/get?api_key={key}&track_name=Song failed\n"
                           f"Authorization: Bearer {bearer}\nCookie: session={cookie}\n"
                           f'{{"token": "{tok}", "pass' f'word": "{word}", "title": "Song"}}')
    with open(os.path.join(logs, applog.file_name(datetime.date.today())), encoding="utf-8") as f:
        raw = f.read()
    for secret in (pw, key, bearer, cookie, tok, word):
        assert secret not in raw.replace("password", ""), secret
    assert "track_name=Song" in raw and '"title": "Song"' in raw, "the rest stays"
    assert raw.count(applog.HIDDEN) == 6


def test_one_file_per_day_the_oldest_removed_after_14_days_or_above_20_mb(logs):
    os.makedirs(logs)
    today = datetime.date.today()
    for back in (20, 14, 13, 1):
        day = today - datetime.timedelta(days=back)
        with open(os.path.join(logs, applog.file_name(day)), "w") as f:
            f.write("x\n")
    with open(os.path.join(logs, "notes.txt"), "w") as f:
        f.write("not a log\n")
    applog.info("app", "today")
    names = sorted(os.listdir(logs))
    keep = [applog.file_name(today - datetime.timedelta(days=b)) for b in (13, 1, 0)]
    assert names == sorted(keep + ["notes.txt"]), "the days before the last 14 go, other files stay"
    # above 20 MB in all: the oldest go (never today's)
    for back in (3, 2):
        with open(os.path.join(logs, applog.file_name(today - datetime.timedelta(days=back))), "wb") as f:
            f.truncate(11 * 1024 * 1024)
    gone = applog.prune(logs, today)
    assert gone == [applog.file_name(today - datetime.timedelta(days=13)),
                    applog.file_name(today - datetime.timedelta(days=3))]
    assert applog.to_remove([(applog.file_name(today), 30 * 1024 * 1024)], today) == []
    # once today's file alone is that large, nothing more is written to it
    big = os.path.join(logs, applog.file_name(today))
    with open(big, "ab") as f:
        f.truncate(applog.MAX_TOTAL_BYTES)
    assert applog.info("app", "too much") is None
    # a new day starts a new file
    tomorrow = datetime.datetime.combine(today + datetime.timedelta(days=1), datetime.time(0, 0, 1))
    assert applog.log(applog.INFO, "app", "next day", now=tomorrow).endswith(applog.file_name(tomorrow.date()))


def test_nothing_is_written_until_a_program_asks(tmp_path):
    applog.stop()
    assert applog.error("scan", "x") is None and not os.path.exists(tmp_path / "logs")


# ------------------------------------------------- failures with their whole text ---
@needs_ffmpeg
def test_a_scan_that_fails_is_logged_with_ffmpegs_words(tmp_path, logs):
    from realhires.verdict import ERROR, analyze_file

    bad = junk(tmp_path)
    r = analyze_file(bad)
    assert r.verdict == ERROR
    assert applog.scan_failure(r) is not None
    (e,) = entries(logs)
    assert (e.level, e.source) == ("ERROR", "scan")
    assert e.message == applog.clean_message(f"{bad} could not be analysed: " + "\n".join(r.reasons))
    assert "ffprobe failed" in e.message or "ffmpeg decode failed" in e.message, e.message
    # results that are not ERROR are not logged
    r.verdict = "REAL HI-RES"
    assert applog.scan_failure(r) is None and len(entries(logs)) == 1


@needs_ffmpeg
def test_a_fix_that_ffmpeg_refuses_is_logged_with_ffmpegs_whole_output(tmp_path, logs):
    from realhires import fix

    bad = junk(tmp_path)
    plan = fix.FixPlan(source=bad, target_rate=44100, target_bits=16, resample=False, output=str(tmp_path / "out.flac"),
                       codec="flac", sample_fmt="s16", replace_original=False, description="16/44.1")
    outcome = fix.run_fix(plan)
    assert not outcome.ok and outcome.message.startswith("FFmpeg failed: ")
    (entry,) = [e for e in entries(logs) if e.source == "fix"]
    assert entry.level == "ERROR" and entry.message.startswith(f"{bad} could not be converted: FFmpeg failed (exit code ")
    assert outcome.message[len("FFmpeg failed: "):] in entry.message
    # a folder that cannot be written to
    blocker = tmp_path / "file-not-folder"
    blocker.write_text("x")
    plan.output = str(blocker / "sub" / "out.flac")
    assert not fix.run_fix(plan).ok
    last = entries(logs)[-1]
    assert last.source == "fix" and last.message.startswith(f"{bad}: cannot write to {blocker / 'sub'}: ")


def test_lyrics_failures_and_retries_are_logged_without_the_users_details(logs):
    from realhires import lyrics

    clock = [0.0]

    def busy(url, headers, timeout):
        assert "Authorization" not in headers
        return 503, {}, b""

    client = lyrics.LrclibClient("https://lrclib.example", transport=busy, min_interval=0, clock=lambda: clock[0],
                                 sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    with pytest.raises(lyrics.LyricsError):
        client.request("/api/get", {"track_name": "Song"})
    refused = lyrics.LrclibClient("https://lrclib.example/?api_key=SECRETKEY",
                                  transport=lambda u, h, t: (400, {}, b'{"message": "duration: bad"}'))
    with pytest.raises(lyrics.LyricsError):
        refused.request("/api/get", {"track_name": "Song"})
    got = [e for e in entries(logs) if e.source == "lyrics"]
    assert [e.level for e in got] == ["WARNING"] * 3 + ["ERROR"] * 2, "each retry, then the failure"
    assert got[0].message.startswith("/api/get: the server is busy; trying again in ")
    assert got[3].message.startswith("No answer from lrclib.example after 4 attempts")
    assert got[4].message == "lrclib.example refused the request (HTTP 400: duration: bad)."
    raw = "".join(open(os.path.join(logs, n), encoding="utf-8").read() for n in applog.log_files(logs))
    assert "SECRETKEY" not in raw and "Song" not in raw, "the song and the user's details stay out"


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_stopped_thread_is_logged(logs):
    applog.install_hooks()

    def boom():
        raise RuntimeError("the worker broke")

    t = threading.Thread(target=boom, name="worker-test")
    t.start()
    t.join()
    (thread,) = [e for e in entries(logs) if e.source == "thread"]
    assert thread.message.startswith("The thread worker-test stopped: Traceback")
    assert "RuntimeError: the worker broke" in thread.message


def test_start_facts_and_diagnostic_information(tmp_path, monkeypatch):
    monkeypatch.setenv("REALHIRES_LOGS", str(tmp_path / "logs"))
    try:
        t = applog.start_app()
        t.join(30)
        (start,) = [e for e in entries(applog.folder()) if e.source == "app"]
        lines = start.message.split("\n")
        from realhires import __version__

        assert lines[0] == f"Started Real-Hi-Res {__version__} (Python version on Python {platform.python_version()})"
        assert lines[1].startswith("System: ") and lines[2].startswith("FFmpeg: ") and len(lines) == 3, \
            "no sound output line: Real-Hi-Res plays nothing"
        applog.error("scan", "first\nsecond")
        text = applog.diagnostic_text()
        assert text.startswith(f"Real-Hi-Res {__version__} (Python version") and "\nSystem: " in text
        assert "\nFFmpeg: " in text and "Sound output" not in text
        assert f"Log folder: {applog.folder()}" in text
        assert "Last errors (1, the newest last):" in text and text.endswith("ERROR   scan: first\n    second\n")
    finally:
        applog.stop()


# --------------------------------------------------------------------- the CLI ---
def _run(cmd, env):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=ROOT)


def _same(entries_):
    return [(e.level, e.source, ADDRESSES.sub("@ ADDR]", e.message)) for e in entries_]


@needs_ffmpeg
def test_cli_log_file(tmp_path):
    os.makedirs(tmp_path / "music")
    bad = junk(tmp_path / "music")
    logfile = tmp_path / "out" / "run.log"
    env = dict(os.environ, PYTHONPATH=ROOT)
    music = str(tmp_path / "music")
    args = ["--no-settings", "--no-cache", "-j", "1", "--no-color"]
    proc = _run([sys.executable, "-m", "realhires", *args, "--log", str(logfile), music], env)
    plain = _run([sys.executable, "-m", "realhires", *args, music], env)
    assert proc.stdout == plain.stdout and proc.stderr == plain.stderr, "the terminal output stays the same"
    got = applog.parse(logfile.read_text(encoding="utf-8"))
    assert [e.source for e in got] == ["app", "scan"]
    assert got[0].message.startswith("Started Real-Hi-Res ") and "(command line, Python version)" in got[0].message
    assert got[0].message.endswith(f"Arguments: {' '.join(args)} --log {logfile} {music}")
    assert got[1].level == "ERROR" and got[1].message.startswith(f"{bad} could not be analysed: ")
    # a second run appends
    _run([sys.executable, "-m", "realhires", *args, "--log", str(logfile), music], env)
    assert [e.source for e in applog.parse(logfile.read_text(encoding="utf-8"))] == ["app", "scan"] * 2
    # the Rust command-line tool writes the same entries (when it is built)
    rust = rust_cli()
    if rust is not None:
        rlog = tmp_path / "rust.log"
        rproc = _run([rust, *args, "--log", str(rlog), music], env)
        rplain = _run([rust, *args, music], env)
        assert rproc.stdout == rplain.stdout and rproc.stderr == rplain.stderr
        rgot = applog.parse(rlog.read_text(encoding="utf-8"))
        assert [e.source for e in rgot] == ["app", "scan"]
        assert "(command line, Rust version)" in rgot[0].message
        assert rgot[0].message.split("\n")[2] == got[0].message.split("\n")[2], "the same FFmpeg"
        assert rgot[0].message.endswith(f"Arguments: {' '.join(args)} --log {rlog} {music}")
        assert _same(rgot[1:]) == _same(got[1:])


@needs_ffmpeg
def test_cli_log_file_holds_lyrics_retries_and_failures(tmp_path):
    from test_lyrics import FakeLrclib, tagged

    song = tagged(tmp_path / "Song.flac", title="Song", artist="Band")
    env = dict(os.environ, PYTHONPATH=ROOT, REALHIRES_LYRICS_INTERVAL="0", NO_PROXY="127.0.0.1,localhost",
               no_proxy="127.0.0.1,localhost")
    runs = {"python": [sys.executable, "-m", "realhires"]}
    if rust_cli() is not None:
        runs["rust"] = [rust_cli()]
    logged = {}
    for name, cmd in runs.items():
        fake = FakeLrclib()
        try:
            fake.answers = [(503, {"Retry-After": "0"}), (400, {})]
            logfile = tmp_path / f"{name}.log"
            proc = _run([*cmd, song, "--no-settings", "--lyrics-only", "--set", f"lyrics_server={fake.url}",
                         "--log", str(logfile)], env)
            assert proc.returncode == 1, proc.stdout + proc.stderr
            logged[name] = applog.parse(logfile.read_text(encoding="utf-8"))
        finally:
            fake.server.shutdown()
        got = logged[name]
        assert [(e.level, e.source) for e in got] == [("INFO", "app"), ("WARNING", "lyrics"), ("ERROR", "lyrics")]
        assert got[1].message == "/api/get: the server is busy; trying again in 0.0 s"
        assert got[2].message.endswith("refused the request (HTTP 400: fake).") and "127.0.0.1" in got[2].message
        assert "Song" not in "".join(e.message for e in got[1:]), "the song's tags stay out"
    if "rust" in logged:  # (each run had a server of its own, on a port of its own)
        port = re.compile(r"127\.0\.0\.1:\d+")
        assert [port.sub("127.0.0.1:PORT", m) for *_, m in _same(logged["rust"][1:])] == \
            [port.sub("127.0.0.1:PORT", m) for *_, m in _same(logged["python"][1:])]


# ------------------------------------------------------------------ the Tk app ---
def _gui_available():
    if not os.environ.get("DISPLAY") and sys.platform.startswith("linux"):
        return False
    try:
        import tkinter

        tkinter.Tk().destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@needs_ffmpeg
@pytest.mark.skipif(not _gui_available(), reason="needs Tkinter and a display")
def test_gui_help_show_log_and_copy_diagnostic_information(tmp_path):
    music = tmp_path / "music"
    music.mkdir()
    bad = junk(music)
    logs = tmp_path / "logs"
    script = tmp_path / "drive.py"
    script.write_text(f"""
import faulthandler, os, sys
sys.path.insert(0, {ROOT!r})
faulthandler.dump_traceback_later(150, exit=True)
def run():
    import tkinter as tk
    from realhires import applog, gui
    root = tk.Tk()
    def fail(exc, val, tb):  # an assertion in a Tk callback must end the test, not hang it
        import traceback
        traceback.print_exception(exc, val, tb)
        os._exit(1)
    root.report_callback_exception = fail
    # the app's main() starts the log; an App made here writes nothing unless asked
    applog.use_folder()
    applog.error("fix", "/music/a.flac could not be converted: FFmpeg failed (exit code 1):\\n[flac] invalid sync code")
    applog.warning("lyrics", "/api/get: the server is busy; trying again in 1.0 s")
    applog.info("app", "Started Real-Hi-Res (a test)")
    app = gui.App(root)
    opened = []
    app.folder_opener = opened.append
    app._add_source({str(music)!r})
    def listed():
        if app.listing or app.lookup_busy:
            return root.after(100, listed)
        app.start_scan()
        root.after(200, scanned)
    def scanned():
        if app.scanning or not app.results:
            return root.after(200, scanned)
        # the scan's failure is in the log, with FFmpeg's words
        scans = [e for e in applog.read_entries() if e.source == "scan"]
        assert len(scans) == 1 and scans[0].level == "ERROR", scans
        assert scans[0].message.startswith({bad!r} + " could not be analysed: "), scans[0].message
        root.after(300, menus)
    def menus():
        for w in root.winfo_children():  # the summary pop-up after the scan
            if isinstance(w, gui.SummaryDialog):
                w.destroy()
        h = app.help_menu
        labels = [h.entrycget(i, "label") for i in range(h.index("end") + 1) if h.type(i) == "command"]
        assert labels == ["Show Log…", "Copy Diagnostic Information", "About Real-Hi-Res"], labels
        # Help -> Copy Diagnostic Information
        h.invoke(1)
        root.update()
        text = root.clipboard_get()
        assert text.startswith("Real-Hi-Res " + gui.__version__ + " (Python version") and "\\nSystem: " in text, text
        assert "\\nFFmpeg: " in text and "Sound output" not in text and "Log folder: " + applog.folder() in text
        assert "Last errors (2, the newest last):" in text and "    [flac] invalid sync code" in text, text
        assert "Diagnostic information copied" in app.status_var.get()
        # Help -> Show Log…: the entries as the files hold them, the newest last
        h.invoke(0)
        root.update()
        w = app.log_window
        assert w is not None and w.win.winfo_ismapped() and w.win.title() == "Log"
        shown = w.text.get("1.0", "end-1c")
        assert shown == applog.entries_text(applog.read_entries()), shown
        assert "    [flac] invalid sync code" in shown and " scan: " in shown
        assert w.text.tag_ranges("ERROR") and w.text.tag_ranges("WARNING") and w.text.tag_ranges("time")
        assert app.show_log() is w, "one window at a time"
        assert applog.folder() in w.note.cget("text") and "for 14 days" in w.note.cget("text")
        # it follows the log as it grows (either version writes to the same files)
        applog.error("scan", "/music/b.flac could not be analysed: ffmpeg decode failed: one\\ntwo")
        assert w.poll() == 1
        assert w.text.get("1.0", "end-1c").endswith(
            "ERROR   scan: /music/b.flac could not be analysed: ffmpeg decode failed: one\\n    two\\n")
        # the level filter: Errors, Warnings, Everything
        assert [b.cget("text") for b in w.filter_buttons] == ["Errors", "Warnings", "Everything"]
        assert w.filter_var.get() == "Everything"
        w.filter_buttons[0].invoke()
        levels = [ln[24:31].strip() for ln in w.text.get("1.0", "end-1c").splitlines() if ln[:4].isdigit()]
        assert levels == ["ERROR"] * 3, levels
        w.set_filter("Warnings")
        assert w.text.get("1.0", "end-1c").count("WARNING") == 1 and "INFO" not in w.text.get("1.0", "end-1c")
        # Copy: the entries shown
        w.copy_b.invoke()
        assert root.clipboard_get() == applog.entries_text(applog.shown(applog.read_entries(), "Warnings"))
        assert w.copy_b.cget("text") == "Copied"
        w.set_filter("Everything")
        # Open Log Folder
        w.folder_b.invoke()
        assert opened == [applog.folder()] and os.path.isdir(opened[0])
        # Esc closes it, as Close and the window's close button do
        w.win.focus_force()
        root.update()
        w.win.event_generate("<Escape>")
        root.update()
        assert app.log_window is None and not w.win.winfo_exists()
        w = app.show_log()
        w.close_b.invoke()
        root.update()
        assert app.log_window is None
        w = app.show_log()
        w.win.tk.eval(w.win.protocol("WM_DELETE_WINDOW"))
        root.update()
        assert app.log_window is None
        # Tk callback errors go into the log (the app's main() installs this)
        seen = []
        root.report_callback_exception = lambda *a: seen.append(a)
        applog.install_tk_hook(root)
        def broken():
            raise ValueError("a button broke")
        root.after(0, broken)
        root.update()
        assert seen, "Tk still reports it"
        last = applog.read_entries()[-1]
        assert last.source == "app" and last.message.startswith("A window action failed: Traceback")
        assert "ValueError: a button broke" in last.message
        root.report_callback_exception = fail
        print("OK")
        app.quit_app()
    root.after(300, listed)
    root.mainloop()
if __name__ == "__main__":
    run()
""", encoding="utf-8")
    env = dict(os.environ, REALHIRES_SETTINGS=str(tmp_path / "gui-settings.json"),
               REALHIRES_RESULTS=str(tmp_path / "results.sqlite"), REALHIRES_LOGS=str(logs))
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=200, env=env)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert proc.stdout.splitlines()[-1] == "OK", out
