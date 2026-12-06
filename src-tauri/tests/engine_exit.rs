//! T57: when the external drive drops off, the banner talks about the drive, not an exit code.

#[path = "../src/engine_exit.rs"]
mod engine_exit;

use engine_exit::{classify, drive_lost, library_reachable, EngineProblem, STATUS_IN_PAGE_ERROR};

/// The code Windows gave the engine on 2026-12-05 when the drive dropped off USB.
const IN_PAGE_ERROR: i32 = STATUS_IN_PAGE_ERROR as i32;

#[test]
fn the_drive_dropping_off_is_recognised_from_the_exit_code() {
    assert!(drive_lost(Some(IN_PAGE_ERROR)));
    assert!(drive_lost(Some(0xC000_009Du32 as i32)), "device not connected");
    assert!(drive_lost(Some(0xC000_000Eu32 as i32)), "no such device");
    assert!(!drive_lost(Some(1)), "an ordinary error");
    assert!(!drive_lost(Some(0xC000_0005u32 as i32)), "an access violation is a crash, not the drive");
    assert!(!drive_lost(None));
}

#[test]
fn a_library_that_cant_be_read_means_the_drive_is_unplugged() {
    assert_eq!(classify(Some(IN_PAGE_ERROR), false), EngineProblem::DriveUnplugged);
    assert_eq!(classify(Some(1), false), EngineProblem::DriveUnplugged);
}

#[test]
fn a_drive_that_is_back_asks_for_a_restart() {
    assert_eq!(classify(Some(IN_PAGE_ERROR), true), EngineProblem::DriveDropped);
    assert_eq!(EngineProblem::DriveDropped.kind(), "drive_dropped");
    assert!(EngineProblem::DriveDropped.message().contains("Restart SecurePhotos"));
}

#[test]
fn any_other_stop_is_the_engine_itself() {
    assert_eq!(classify(Some(1), true), EngineProblem::EngineStopped);
    assert_eq!(classify(None, true), EngineProblem::EngineStopped);
    assert_eq!(EngineProblem::EngineStopped.kind(), "engine_stopped");
}

#[test]
fn the_messages_use_plain_words() {
    for problem in [EngineProblem::DriveUnplugged, EngineProblem::DriveDropped, EngineProblem::EngineStopped] {
        let text = problem.message();
        assert!(!text.to_lowercase().contains("0x"), "{text}");
        assert!(!text.to_lowercase().contains("exit"), "{text}");
        assert!(!text.contains('\u{2014}'), "no em dashes: {text}");
    }
}

#[test]
fn the_library_folder_is_checked_on_disk() {
    let here = std::env::temp_dir();
    assert!(library_reachable(&here));
    assert!(!library_reachable(&here.join("securephotos-no-such-library-t57")));
    let file = here.join(format!("securephotos-t57-{}.txt", std::process::id()));
    std::fs::write(&file, b"not a folder").unwrap();
    assert!(!library_reachable(&file), "a file is not a library folder");
    let _ = std::fs::remove_file(&file);
}

/// Windows reports a program it ended this way with the code as a negative number; the check
/// must still see it.
#[cfg(windows)]
#[test]
fn a_real_process_ended_with_the_in_page_error_is_recognised() {
    let status = std::process::Command::new("cmd")
        .args(["/C", &format!("exit {}", IN_PAGE_ERROR)])
        .status()
        .expect("cmd runs");
    assert_eq!(status.code().map(|code| code as u32), Some(STATUS_IN_PAGE_ERROR));
    assert!(drive_lost(status.code()));
    assert_eq!(classify(status.code(), true), EngineProblem::DriveDropped);
}
