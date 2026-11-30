# Brief for one work package of Universal Music Player 2.5

You are building one part of version 2.5 of **Universal Music Player** (the music player that Real-Hi-Res became).
You work in your own git worktree (an isolated copy of the repository, branched from the lead's branch `player-2.5`);
other helpers build other parts in their own worktrees at the same time, and the lead merges all of them afterwards.
Your task message names your part and the item(s) of the specification you build.

## The project in one page

- Two desktop apps that must behave the same: **Python/Tk** (`realhires/gui.py`, `realhires/player_*.py`, engine
  `realhires/player.py`) and **Rust/egui** (`rust/crates/gui/src/*.rs`, engine `audio.rs`). The shared maths and data
  live in core modules that exist in both languages (`realhires/<name>.py` and `rust/crates/core/src/<name>.rs`) and
  are checked against each other with JSON vectors: the Python core is written first, a generator script writes
  `rust/crates/core/tests/python_<name>.json`, and a Rust test reads it.
- `docs/player-spec.md` specifies the player. **Your part is in its last section, "2.5"**: read your item(s) there
  first, then the older sections they refer to (2.3 and 2.4 describe what exists). `CLAUDE.md` describes every file
  and many gotchas; it is very long (170 KB), so search it (`grep -n`) for the modules you touch instead of reading
  it whole, and do read its "Conventions and gotchas" entries about the player, Tk, egui, languages and CI lessons.
  `i18n/AGENT-BRIEF.md` explains the translation API (`tr()`, `tr!()`, `tr_name()`, `tr_text()`, `N_()`).
- Every text the apps show is English in the code and passed through `tr()`/`tr!()`; every new text needs its
  Japanese in **your own file** `i18n/ja/<number>-<part>-2.5.json` (the number is in your task; format as the other
  files there, glossary in `i18n/GLOSSARY.md`), then `python tests/i18n_keys.py --merge` rebuilds
  `realhires/assets/lang/ja.json` and `python rust/tools/gen_i18n_vectors.py` its vectors (the lead regenerates both
  again when merging, so conflicts there do not matter).

## Rules

1. **Both apps, same behaviour.** Build your part in the Python app and in the Rust app. Shared logic goes into a
   core module in both languages with vectors (write your own generator `rust/tools/gen_<part>_vectors.py` and your
   own Rust test file under `rust/crates/core/tests/`; `rust/tools/gen_mood_vectors.py` and `moods_vectors.rs` are a
   small example. Do not add to `gen_player_vectors.py` unless you change a module it already covers; then re-run it).
2. **Keep your footprint in the big shared files small**, because several helpers edit them at once and the lead must
   merge: put your code in new modules/files (as 2.4 did with `player_moods.py`/`moodpages.rs`,
   `player_places.py`/`places.rs`, `leaderboard.rs`) and add only short hooks to `player_gui.py`, `player_pages.py`,
   `player_windows.py`, `player.rs`, `pages.rs`, `app.rs`, `settings.py`/`settings.rs`, `playerstate.py`/`.rs`. Put a new
   setting where your task says. Do not reformat or reorder code you do not need to change.
3. **Do not edit**: `CLAUDE.md`, `README.md`, `packaging/*` (release notes, READMEs), the version numbers, `docs/*.png`.
   In `docs/player-spec.md` you may only add a short "Settled while building" paragraph at the end of your own item.
   The lead writes the docs from your report.
4. **Tests.** Add tests for your part: Python in a new file `tests/test_<part>_25.py` (GUI tests run in a subprocess
   with a `__main__` guard, as `tests/test_stats_24.py`, `tests/test_moods_gui.py` or `tests/test_now_playing_23.py`
   do; they play with `REALHIRES_AUDIO_BACKEND=null` and keep every `REALHIRES_*` file in a temp folder), Rust in your
   module's `#[cfg(test)]` or as the headless player tests in `rust/crates/gui/src/` do. Tests must never contact a
   real service (use the fakes in `tests/`), must pass at a 1024 × 768 screen too
   (`xvfb-run -a -s "-screen 0 1024x768x24"`), and must not depend on a fast machine (this one is shared and slow
   while others build; CI's macOS and Windows runners are slower still): wait for conditions, not for times.
5. **Look at what you built.** Run each app under `xvfb-run`, open your part, take a screenshot
   (`import -window root /tmp/…/shot.png`, or the test helpers' own way) and look at it with the Read tool, in English
   and in Japanese (`{"language": "日本語"}` in the settings file), at 1600 × 1000 and at 1024 × 768. Fix what looks
   wrong (cut-off texts, overlaps, wrong colours in the dark theme).
6. **No new runtime dependency for the Python app** (it has NumPy and miniaudio only; the standard library and FFmpeg
   do the rest). A new Rust crate is fine when really needed, if it builds on Windows, macOS and Linux (glibc 2.28)
   and its licence fits GPL-3.0-only; say so in your report.
7. **Commit your work in your worktree** (several commits are fine; `git add` only your files). End every commit
   message with these two lines, after an empty line:
   `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`
   `Claude-Session: https://claude.ai/code/session_013PCXiocjo2HQ81LSAUZkZU`
   Never push, never create pull requests, never touch another worktree or `/home/user/Real-Hi-Res` itself (reading
   it is fine).
8. If the specification is unclear or cannot be built as written, choose the closest thing that serves what the user
   asked for (their words are quoted under each item), build it, and write the decision into "Settled while
   building" and your report. Never leave a stub that pretends to work: if something could not be built or verified,
   say so plainly in the report.

## Tools on this machine

- Python: **`/home/user/venv312/bin/python`** (3.12 with Tk, NumPy, miniaudio, pytest). GUI tests and the apps need a
  display: `xvfb-run -a …` (ImageMagick `import`, `xdotool` and Japanese fonts are installed). The plain `python3`
  has no Tk.
- Rust: before your first build, copy the lead's build cache so you do not compile every dependency again:
  `cp -r /home/user/Real-Hi-Res/rust/target rust/target` (from your worktree's root; it is about 2 GB, do it once).
  Then `cd rust && CARGO_BUILD_JOBS=2 cargo build --release` and `CARGO_BUILD_JOBS=2 cargo test --release -p <crate>`
  (the crates are `realhires` = core, `realhires-cli`, `realhires-gui`; check `rust/Cargo.toml` and
  `rust/crates/*/Cargo.toml` for the exact names). The machine has 4 cores and 15 GB for all helpers together, so
  always pass `CARGO_BUILD_JOBS=2`, never run two cargo commands at once, and run long test suites one at a time.
- `tests/test_rust_parity.py` needs the release build of the Rust CLI in your worktree (`rust/target/release/realhires`).
- FFmpeg and ffprobe are on the PATH (the distro's build; CI uses other static builds, so check that a filter or
  option you rely on exists with `ffmpeg -filters` / `-h filter=<name>` and handle its absence).

## Before you finish

Run, and quote the result lines in your report:
- your own new tests (Python and Rust);
- the Rust core tests and the Rust GUI tests (`cargo test --release -p realhires`, then `-p realhires-gui`);
- the Python tests that cover what you touched, and once the whole suite:
  `xvfb-run -a -s "-screen 0 1600x1000x24" /home/user/venv312/bin/python -m pytest -q -p no:cacheprovider`
  (a failure that also fails without your change, or that passes when run alone, is worth a line in the report but is
  not yours to fix);
- `python tests/i18n_keys.py` must report nothing untranslated for your files.

## Your report (your final message)

1. What you built, per spec point, in both apps (and anything of your item you did **not** build or could not
   verify, with the reason).
2. Decisions you took where the spec was open ("Settled while building").
3. Files added and files changed (the shared files with a word on what the hook is).
4. New settings, player-state keys, file formats, environment variables, Rust crates.
5. Tests: what you ran and the result lines; known flaky or slow tests.
6. Text for the docs, ready to paste: one paragraph for the release notes (user's language, what they can now do and
   where to click) and the facts `CLAUDE.md` should record (modules, functions, gotchas you hit).
7. The name of your branch and its last commit.
