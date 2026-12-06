//! Why the photo engine stopped, in words the person can act on (T57).
//!
//! The app and its library run from an external drive. When the drive drops off USB, Windows
//! can no longer read the engine's program from it and ends the engine with an "in-page" error
//! (0xC0000006, seen on 2026-12-05). The banner then talks about the drive instead of showing
//! that code.

use std::path::Path;

/// Windows ended the program because it couldn't read part of it from the drive.
pub const STATUS_IN_PAGE_ERROR: u32 = 0xC000_0006;
/// The drive the program was read from is gone.
pub const STATUS_NO_SUCH_DEVICE: u32 = 0xC000_000E;
/// The drive is no longer connected.
pub const STATUS_DEVICE_NOT_CONNECTED: u32 = 0xC000_009D;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EngineProblem {
    /// The library's drive can't be reached now.
    DriveUnplugged,
    /// The drive dropped off and is back. The app itself also runs from it, so it must restart.
    DriveDropped,
    /// The engine stopped for some other reason.
    EngineStopped,
}

/// Whether an exit code says the engine's drive went away.
pub fn drive_lost(exit_code: Option<i32>) -> bool {
    matches!(
        exit_code.map(|code| code as u32),
        Some(STATUS_IN_PAGE_ERROR | STATUS_NO_SUCH_DEVICE | STATUS_DEVICE_NOT_CONNECTED)
    )
}

/// Whether the library folder can be read right now.
pub fn library_reachable(dir: &Path) -> bool {
    std::fs::metadata(dir).map(|meta| meta.is_dir()).unwrap_or(false)
}

/// Why the engine stopped, from its exit code and whether the library can be read now.
pub fn classify(exit_code: Option<i32>, library_reachable: bool) -> EngineProblem {
    if !library_reachable {
        EngineProblem::DriveUnplugged
    } else if drive_lost(exit_code) {
        EngineProblem::DriveDropped
    } else {
        EngineProblem::EngineStopped
    }
}

impl EngineProblem {
    /// The name the app's banner uses to pick its title and buttons.
    pub fn kind(self) -> &'static str {
        match self {
            EngineProblem::DriveUnplugged => "drive_unplugged",
            EngineProblem::DriveDropped => "drive_dropped",
            EngineProblem::EngineStopped => "engine_stopped",
        }
    }

    /// What to do, shown under the banner's title.
    pub fn message(self) -> &'static str {
        match self {
            EngineProblem::DriveUnplugged => {
                "Plug it back in, straight into the computer rather than through a hub if you can, then click Recheck."
            }
            EngineProblem::DriveDropped => {
                "The photo engine stopped because the drive was unplugged for a moment. Restart SecurePhotos to carry on. If this keeps happening, plug the drive straight into the computer rather than through a hub, or try another cable."
            }
            EngineProblem::EngineStopped => {
                "Click Start Engine to try again. If it stops again, View Logs shows what went wrong."
            }
        }
    }
}
