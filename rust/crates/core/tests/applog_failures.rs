//! The error log (1.13.0): the failures the Rust version logs are written with their whole
//! text, as the Python version writes them (`tests/test_applog.py`): a scan result that is
//! ERROR, a fix that FFmpeg refuses (with FFmpeg's whole output), and LRCLIB's retries and
//! failures.  One test, in a test program of its own, because the log is one state of the
//! process.

use realhires::applog::{self, Entry};
use realhires::fix::{run_fix, Backup, FixPlan};
use realhires::lyrics::{LrclibClient, LyricsError};
use realhires::settings::Settings;
use realhires::verdict::{analyze_file, Verdict};

fn junk(dir: &std::path::Path) -> String {
    let path = dir.join("broken.flac");
    let mut bytes = b"fLaC".to_vec();
    for _ in 0..40 {
        bytes.extend(0u8..=255);
    }
    std::fs::write(&path, bytes).unwrap();
    path.to_string_lossy().into_owned()
}

#[test]
fn failures_are_logged_with_their_whole_text() {
    let tmp = std::env::temp_dir().join(format!("rhr-applog-failures-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&tmp);
    std::fs::create_dir_all(&tmp).unwrap();
    let file = tmp.join("run.log");
    let read = || -> Vec<Entry> { applog::parse(&std::fs::read_to_string(&file).unwrap_or_default()) };
    // nothing is written until a program asks
    assert!(applog::error("scan", "x").is_none());
    applog::use_file(&file);
    let bad = junk(&tmp);

    // a scan result that is ERROR, with its whole reason
    let r = analyze_file(&bad, None, false, false, None);
    assert_eq!(r.verdict, Verdict::Error);
    assert!(applog::scan_failure(&r).is_some());
    let entries = read();
    assert_eq!(entries.len(), 1, "{entries:?}");
    let scan = &entries[0];
    assert_eq!((scan.level.as_str(), scan.source.as_str()), ("ERROR", "scan"));
    assert_eq!(scan.message, applog::clean_message(&format!("{bad} could not be analysed: {}", r.reasons.join("\n"))));

    // a fix that FFmpeg refuses: FFmpeg's whole output
    let plan = FixPlan {
        source: bad.clone(),
        target_rate: 44100,
        target_bits: 16,
        resample: false,
        output: tmp.join("out.flac").to_string_lossy().into_owned(),
        codec: "flac".into(),
        sample_fmt: Some("s16".into()),
        replace_original: false,
        description: "16/44.1".into(),
        backup: Backup::Folder,
        backup_dir: None,
        notes: vec![],
        dither: false,
        channels: 2,
        source_rate: 0,
        exact_ratio: 0,
        frames: None,
        offset: 0,
        context_before: None,
        context_after: None,
    };
    let outcome = run_fix(&plan, &Settings::default());
    assert!(!outcome.ok && outcome.message.starts_with("FFmpeg failed: "), "{}", outcome.message);
    let fix: Vec<Entry> = read().into_iter().filter(|e| e.source == "fix").collect();
    assert_eq!(fix.len(), 1, "{fix:?}");
    assert_eq!(fix[0].level, "ERROR");
    assert!(
        fix[0].message.starts_with(&format!("{bad} could not be converted: FFmpeg failed (exit code ")),
        "{}",
        fix[0].message
    );
    assert!(fix[0].message.contains(&outcome.message["FFmpeg failed: ".len()..]), "{}", fix[0].message);

    // LRCLIB: each retry is a warning, the failure an error (never the user's details)
    let clock = std::sync::Arc::new(std::sync::Mutex::new(0.0f64));
    let (c1, c2) = (clock.clone(), clock.clone());
    let mut client = LrclibClient::new("https://lrclib.example")
        .with_transport(Box::new(|_url, headers, _t| {
            assert!(headers.iter().all(|(k, _)| *k != "Authorization"));
            Ok((503, vec![], vec![]))
        }))
        .with_min_interval(0.0)
        .with_clock(move || *c1.lock().unwrap(), move |s| *c2.lock().unwrap() += s);
    let got = client.request("/api/get", &[("track_name".into(), "Song".into())]);
    assert!(matches!(got, Err(LyricsError::Failed(_))));
    let lyrics: Vec<Entry> = read().into_iter().filter(|e| e.source == "lyrics").collect();
    let levels: Vec<&str> = lyrics.iter().map(|e| e.level.as_str()).collect();
    assert_eq!(levels, ["WARNING", "WARNING", "WARNING", "ERROR"], "{lyrics:?}");
    assert!(lyrics[0].message.starts_with("/api/get: the server is busy; trying again in "), "{}", lyrics[0].message);
    assert!(lyrics[3].message.starts_with("No answer from lrclib.example after 4 attempts"), "{}", lyrics[3].message);

    applog::stop();
    assert!(applog::error("scan", "after stop").is_none());
    let _ = std::fs::remove_dir_all(&tmp);
}
