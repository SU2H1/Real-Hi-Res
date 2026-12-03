"""Help → Show Log… and Help → Copy Diagnostic Information (1.13.0, ported from
Universal Music Player 2.6, where they are `realhires/player_log.py`).

The log itself is `applog.py` (shared with the Rust version, which writes the same
files).  `LogWindow` shows it as it grows, like a terminal: the last entries when it
opens, then every half second what either version wrote since (`applog.Follower`),
scrolling along while the view is at the end.  Its level filter (Errors, Warnings,
Everything) chooses which entries are shown, Copy puts the shown entries on the
clipboard, Open Log Folder opens the folder in the file manager, and Close (or Esc)
closes it.  Copy Diagnostic Information puts the app's version, the system, FFmpeg, the
log folder and the last ten errors on the clipboard, for pasting into an issue.
One window at a time (`App.log_window`).
"""

from __future__ import annotations

import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Callable, List, Optional

from . import applog

if TYPE_CHECKING:  # pragma: no cover
    from .gui import App

POLL_MS = 500           # how often the window looks for new entries
COPIED_MS = 1500        # how long the Copy button says "Copied"
LEVEL_COLOURS = {applog.ERROR: "#a3122a", applog.WARNING: "#b26a00"}
TIME_COLOUR = "#808080"


class LogMixin:
    """The two actions of the Help menu (see the module's docstring), mixed into `gui.App`."""

    def _init_log(self: "App") -> None:
        self.log_window: Optional[LogWindow] = None
        self.folder_opener: Optional[Callable[[str], None]] = None  # how folders are opened (tests record them)

    def show_log(self: "App") -> "LogWindow":
        """Help → Show Log…: the log window (raised when it is open already)."""
        if self.log_window is not None and self.log_window.alive():
            self.log_window.win.deiconify()
            self.log_window.win.lift()
            return self.log_window
        self.log_window = LogWindow(self)
        return self.log_window

    def diagnostic_text(self: "App") -> str:
        return applog.diagnostic_text(None)

    def copy_diagnostics(self: "App") -> str:
        """Help → Copy Diagnostic Information: the text on the clipboard."""
        text = self.diagnostic_text()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("Diagnostic information copied: the version, the system, FFmpeg and the last "
                            "errors. Paste it into an issue.")
        return text

    def open_log_folder(self: "App") -> str:
        """Open Log Folder (made when it does not exist yet); returns the folder."""
        from .gui import open_with_default_app

        where = applog.folder()
        try:
            os.makedirs(where, exist_ok=True)
            (self.folder_opener or open_with_default_app)(where)
        except OSError as exc:
            parent = self.log_window.win if self.log_window is not None and self.log_window.alive() else self.root
            messagebox.showerror("Open Log Folder", f"The log folder {where} could not be opened: {exc}",
                                 parent=parent)
        return where


class LogWindow:
    """See the module's docstring."""

    def __init__(self, app: "App"):
        self.app = app
        self.follower = applog.Follower()
        self.entries: List[applog.Entry] = []
        self.choice = "Everything"
        self._job: Optional[str] = None
        self._copied_job: Optional[str] = None
        self.win = tk.Toplevel(app.root)
        self.win.title("Log")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda e: self.close())
        self.win.resizable(True, True)
        self.win.minsize(520, 320)
        box = ttk.Frame(self.win, padding=12)
        box.pack(fill="both", expand=True)
        top = ttk.Frame(box)
        top.pack(fill="x")
        self.filter_var = tk.StringVar(self.win, value=self.choice)
        self.filter_buttons = []
        for choice in applog.FILTERS:
            b = ttk.Radiobutton(top, text=choice, value=choice, variable=self.filter_var, style="Toolbutton",
                                command=self._filter_changed)
            b.pack(side="left")
            self.filter_buttons.append(b)
        self.close_b = ttk.Button(top, text="Close", command=self.close)
        self.close_b.pack(side="right")
        self.folder_b = ttk.Button(top, text="Open Log Folder", command=app.open_log_folder)
        self.folder_b.pack(side="right", padx=(0, 6))
        self.copy_b = ttk.Button(top, text="Copy", command=self.copy)
        self.copy_b.pack(side="right", padx=(0, 6))
        self.note = ttk.Label(box, text="", foreground="#555", wraplength=640, justify="left")
        self.note.pack(side="bottom", anchor="w", pady=(8, 0))
        body = ttk.Frame(box)
        body.pack(fill="both", expand=True, pady=(10, 0))
        try:
            mono = tkfont.nametofont("TkFixedFont").copy()
        except tk.TclError:
            mono = tkfont.Font(family="Courier")
        mono.configure(size=-12)
        self.font = mono
        self.text = tk.Text(body, wrap="char", font=mono, bd=1, relief="solid", highlightthickness=0, padx=8,
                            pady=6, width=96, height=26, undo=False, background="#ffffff", foreground="#1a1a1a")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for level, colour in LEVEL_COLOURS.items():
            self.text.tag_configure(level, foreground=colour)
        self.text.tag_configure("time", foreground=TIME_COLOUR)
        # read-only, but the text can be chosen and copied with the keys
        self.text.bind("<Key>", self._key)
        self.entries = self.follower.start()
        self._fill()
        self.win.update_idletasks()
        root = app.root
        x = root.winfo_rootx() + max((root.winfo_width() - self.win.winfo_reqwidth()) // 2, 0)
        y = root.winfo_rooty() + max((root.winfo_height() - self.win.winfo_reqheight()) // 3, 0)
        self.win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.win.lift()
        self.close_b.focus_set()
        self._job = self.win.after(POLL_MS, self._poll)

    # ---- drawing ------------------------------------------------------------
    def _key(self, e) -> Optional[str]:
        if (e.state & 0x4 or e.state & 0x8) and e.keysym.lower() in ("c", "a"):
            return None  # copy and select all
        if e.keysym == "Escape":
            self.close()
            return "break"
        if e.keysym in ("Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End", "Tab"):
            return None
        return "break"

    def shown(self) -> List[applog.Entry]:
        return applog.shown(self.entries, self.choice)

    def _insert(self, entries: List[applog.Entry]) -> None:
        for e in entries:
            text = e.text()
            self.text.insert("end", text[:23], ("time",))
            self.text.insert("end", text[23:] + "\n", (e.level,))

    def _fill(self) -> None:
        self.text.delete("1.0", "end")
        shown = self.shown()
        self._insert(shown)
        self.text.see("end")
        self._note(len(shown))

    def _note(self, count: int) -> None:
        where = self.follower.folder()
        if not self.entries:
            text = f"Nothing has been written to the log yet. It is kept in {where}."
        else:
            text = (f"{count:,} of the last {len(self.entries):,} entries are shown. The log is kept in {where} "
                    f"for {applog.KEEP_DAYS} days.")
        self.note.configure(text=text)

    # ---- actions ------------------------------------------------------------
    def _filter_changed(self) -> None:
        self.choice = self.filter_var.get()
        self._fill()

    def set_filter(self, choice: str) -> None:
        self.filter_var.set(choice)
        self._filter_changed()

    def copy(self) -> str:
        """Copy: the entries shown, as the log holds them."""
        text = applog.entries_text(self.shown())
        self.win.clipboard_clear()
        self.win.clipboard_append(text)
        self.copy_b.configure(text="Copied")
        if self._copied_job is not None:
            self.win.after_cancel(self._copied_job)
        self._copied_job = self.win.after(COPIED_MS, self._copied_back)
        return text

    def _copied_back(self) -> None:
        self._copied_job = None
        try:
            if self.copy_b.winfo_exists():
                self.copy_b.configure(text="Copy")
        except tk.TclError:
            pass

    def poll(self) -> int:
        """Show what was written since; returns how many entries came."""
        new = self.follower.poll()
        if not new:
            return 0
        at_end = self.text.yview()[1] >= 0.999
        self.entries = (self.entries + new)[-applog.MAX_SHOWN:]
        if len(self.entries) >= applog.MAX_SHOWN:
            self._fill()  # (the oldest went)
        else:
            self._insert(applog.shown(new, self.choice))
            if at_end:
                self.text.see("end")
            self._note(len(self.shown()))
        return len(new)

    def _poll(self) -> None:
        self._job = None
        if not self.alive():
            return
        try:
            self.poll()
        except tk.TclError:
            return
        self._job = self.win.after(POLL_MS, self._poll)

    def alive(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def close(self) -> None:
        for job in (self._job, self._copied_job):
            if job is not None:
                try:
                    self.win.after_cancel(job)
                except tk.TclError:
                    pass
        self._job = self._copied_job = None
        if self.app.log_window is self:
            self.app.log_window = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass


__all__ = ["LogMixin", "LogWindow", "POLL_MS", "COPIED_MS"]
