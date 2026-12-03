//! Help → Show Log… and Help → Copy Diagnostic Information (1.13.0, ported from
//! Universal Music Player 2.6); the Tk app's `realhires/logwindow.py`.
//!
//! The log itself is `realhires::applog` (shared with the Python version, which writes the
//! same files).  `LogWindow` shows it as it grows, like a terminal: the last entries when
//! it opens, then every half second what either version wrote since (`applog::Follower`),
//! following the end while the view is there.  Its level filter (Errors, Warnings,
//! Everything) chooses the entries shown, Copy puts them on the clipboard, Open Log Folder
//! opens the folder, and Close (or Esc) closes it.  Copy Diagnostic Information puts the
//! version, the system, FFmpeg, the log folder and the last ten errors on the clipboard,
//! for pasting into an issue.  One window at a time (`App::log_win`).

use std::time::{Duration, Instant};

use egui::{text::LayoutJob, Align2, FontId, RichText, TextFormat};
use realhires::applog::{self, Entry};

use crate::app::App;
use crate::style::hex;

/// How often the window looks for new entries.
pub const POLL: Duration = Duration::from_millis(500);
/// How long the Copy button says "Copied".
pub const COPIED: Duration = Duration::from_millis(1500);
/// The status line after Copy Diagnostic Information (the same text as the Python app's).
pub const DIAGNOSTICS_COPIED: &str =
    "Diagnostic information copied: the version, the system, FFmpeg and the last errors. Paste it into an issue.";

/// The Show Log window.
pub struct LogWindow {
    pub follower: applog::Follower,
    pub entries: Vec<Entry>,
    /// The filter: an index of `applog::FILTERS` (Everything when it opens).
    pub choice: usize,
    polled: Instant,
    /// What Copy put on the clipboard last, and when (it says "Copied" for a moment).
    pub copied: Option<(String, Instant)>,
    /// The shown entries as one coloured text (made again when they change).
    job: Option<LayoutJob>,
}

impl LogWindow {
    pub fn new(dir: Option<std::path::PathBuf>) -> Self {
        let mut follower = applog::Follower::new(dir);
        let entries = follower.start();
        LogWindow { follower, entries, choice: 2, polled: Instant::now(), copied: None, job: None }
    }

    pub fn filter(&self) -> &'static str {
        applog::FILTERS[self.choice.min(applog::FILTERS.len() - 1)]
    }

    pub fn set_filter(&mut self, choice: usize) {
        self.choice = choice.min(applog::FILTERS.len() - 1);
        self.job = None;
    }

    pub fn shown(&self) -> Vec<Entry> {
        applog::shown(&self.entries, self.filter())
    }

    /// Take what was written since; returns how many entries came.
    pub fn poll(&mut self) -> usize {
        self.polled = Instant::now();
        let new = self.follower.poll();
        if new.is_empty() {
            return 0;
        }
        let n = new.len();
        self.entries.extend(new);
        let over = self.entries.len().saturating_sub(applog::MAX_SHOWN);
        self.entries.drain(..over);
        self.job = None;
        n
    }

    /// The entries shown, as the log holds them (Copy).
    pub fn copy_text(&self) -> String {
        applog::entries_text(&self.shown())
    }

    /// The entries shown as they are drawn (the tests read it).
    pub fn job(&mut self) -> LayoutJob {
        if let Some(j) = &self.job {
            return j.clone();
        }
        let font = FontId::monospace(12.0);
        let mut job = LayoutJob::default();
        for e in self.shown() {
            let text = e.text() + "\n";
            let color = match e.level.as_str() {
                applog::ERROR => hex(0xa3122a),
                applog::WARNING => hex(0xb26a00),
                _ => hex(0x1a1a1a),
            };
            let (time, rest) = text.split_at(23.min(text.len()));
            job.append(time, 0.0, TextFormat::simple(font.clone(), hex(0x808080)));
            job.append(rest, 0.0, TextFormat::simple(font.clone(), color));
        }
        self.job = Some(job.clone());
        job
    }

    /// The note under the entries.
    pub fn note(&self) -> String {
        let folder = self.follower.folder().to_string_lossy().into_owned();
        if self.entries.is_empty() {
            format!("Nothing has been written to the log yet. It is kept in {folder}.")
        } else {
            format!(
                "{} of the last {} entries are shown. The log is kept in {folder} for {} days.",
                thousands(self.shown().len()),
                thousands(self.entries.len()),
                applog::KEEP_DAYS
            )
        }
    }
}

/// Python's `f"{n:,}"`.
fn thousands(n: usize) -> String {
    let s = n.to_string();
    let mut out = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

/// Open a folder in the file manager (in the tests only recorded: `OPENED`).
fn open_dir(dir: &str) {
    #[cfg(test)]
    OPENED.with(|o| o.borrow_mut().push(dir.to_string()));
    #[cfg(not(test))]
    crate::style::open_with_default_app(dir);
}

#[cfg(test)]
thread_local! {
    /// The folders Open Log Folder opened on this thread (tests).
    pub static OPENED: std::cell::RefCell<Vec<String>> = const { std::cell::RefCell::new(Vec::new()) };
}

impl App {
    /// Help → Show Log…: the log window (it stays as it is when it is open already).
    pub fn show_log(&mut self) {
        if self.log_win.is_none() {
            self.log_win = Some(LogWindow::new(Some(applog::current_folder())));
        }
    }

    /// The text of Copy Diagnostic Information.
    pub fn diagnostic_text(&self) -> String {
        applog::diagnostic_text(None)
    }

    /// Help → Copy Diagnostic Information: the text on the clipboard.
    pub fn copy_diagnostics(&mut self, ctx: &egui::Context) -> String {
        let text = self.diagnostic_text();
        ctx.copy_text(text.clone());
        self.status = DIAGNOSTICS_COPIED.into();
        text
    }

    /// Open Log Folder (made when it does not exist yet); returns the folder.
    pub fn open_log_folder(&mut self) -> std::path::PathBuf {
        let dir = self.log_win.as_ref().map(|w| w.follower.folder()).unwrap_or_else(applog::current_folder);
        match std::fs::create_dir_all(&dir) {
            Ok(()) => open_dir(&dir.to_string_lossy()),
            Err(e) => {
                self.info = Some((
                    "Open Log Folder".into(),
                    format!("The log folder {} could not be opened: {e}", dir.display()),
                ));
            }
        }
        dir
    }
}

/// The Show Log window, when it is open.
pub fn log_window(app: &mut App, ctx: &egui::Context) {
    let Some(mut w) = app.log_win.take() else { return };
    if w.polled.elapsed() >= POLL {
        w.poll();
    }
    ctx.request_repaint_after(POLL);
    let mut open = true;
    let mut close = false;
    let mut open_folder = false;
    let screen = ctx.content_rect();
    let width = (screen.width() - 40.0).clamp(360.0, 900.0);
    let height = (screen.height() - 80.0).clamp(240.0, 640.0);
    egui::Window::new("Log")
        .id(egui::Id::unique("realhires-log-window"))
        .open(&mut open)
        .collapsible(false)
        .resizable(true)
        .default_size([width, height])
        .max_width(screen.width() - 20.0)
        .max_height(screen.height() - 20.0)
        .pivot(Align2::CENTER_CENTER)
        .default_pos(screen.center())
        .show(ctx, |ui| {
            ui.horizontal_wrapped(|ui| {
                for (i, label) in applog::FILTERS.iter().enumerate() {
                    if ui.selectable_label(w.choice == i, *label).clicked() {
                        w.set_filter(i);
                    }
                }
                ui.add_space(16.0);
                let copied = w.copied.as_ref().is_some_and(|(_, at)| at.elapsed() < COPIED);
                if ui.button(if copied { "Copied" } else { "Copy" }).clicked() {
                    let text = w.copy_text();
                    ui.ctx().copy_text(text.clone());
                    w.copied = Some((text, Instant::now()));
                }
                if copied {
                    ui.ctx().request_repaint_after(COPIED);
                }
                open_folder = ui.button("Open Log Folder").clicked();
                close = ui.button("Close").clicked();
            });
            ui.add_space(8.0);
            let job = w.job();
            let list_h = (ui.available_height() - 40.0).max(120.0);
            egui::Frame::new().fill(egui::Color32::WHITE).stroke((1.0, hex(0xcccccc))).inner_margin(8).show(ui, |ui| {
                egui::ScrollArea::both()
                    .id_salt("log-entries")
                    .stick_to_bottom(true)
                    .auto_shrink([false, false])
                    .max_height(list_h)
                    .show(ui, |ui| {
                        ui.add(egui::Label::new(job).selectable(true).extend());
                    });
            });
            ui.add_space(6.0);
            ui.add(egui::Label::new(RichText::new(w.note()).small().color(hex(0x555555))).wrap());
        });
    if open && !close {
        app.log_win = Some(w);
    }
    if open_folder {
        app.open_log_folder();
    }
}
