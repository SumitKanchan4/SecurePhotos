//! T2: the library and the window's browser profile stay together, next to the app.

#[path = "../src/library.rs"]
mod library;

use library::{browser_args, choose_library_dir, update_install_dir_arg, webview_profile_dir};
use std::path::{Path, PathBuf};

#[test]
fn an_installed_app_keeps_its_library_next_to_it() {
    let app = Path::new(r"E:\SecurePhotos");
    assert_eq!(choose_library_dir(None, None, None, Some(app)), PathBuf::from(r"E:\SecurePhotos\data"));
}

#[test]
fn the_browser_profile_lives_inside_the_library() {
    let library = choose_library_dir(None, None, None, Some(Path::new(r"F:\SecurePhotos")));
    let profile = webview_profile_dir(&library);
    assert!(profile.starts_with(&library), "{profile:?} is outside {library:?}");
    assert_eq!(profile, PathBuf::from(r"F:\SecurePhotos\data\webview"));
}

#[test]
fn development_settings_come_first_in_the_engines_order() {
    let env = Path::new(r"C:\Temp\test-library");
    let file = Path::new(r"D:\JointTest");
    let root = Path::new(r"C:\Code\SecurePhotos");
    let app = Path::new(r"C:\Code\SecurePhotos\src-tauri\target\debug");
    assert_eq!(choose_library_dir(Some(env), Some(file), Some(root), Some(app)), env);
    assert_eq!(choose_library_dir(Some(Path::new("")), Some(file), Some(root), Some(app)), file);
    assert_eq!(choose_library_dir(None, None, Some(root), Some(app)), root.join("data"));
}

#[test]
fn an_update_installs_into_the_folder_the_app_runs_from() {
    assert_eq!(update_install_dir_arg(Path::new(r"G:\My Photos App")), r"/D=G:\My Photos App");
}

/// T42: the cache limit replaces wry's own browser arguments, so they must still be there.
#[test]
fn the_browser_keeps_its_defaults_and_gets_a_cache_limit() {
    let args = browser_args();
    assert!(args.contains("--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection"));
    assert!(args.contains("--autoplay-policy=no-user-gesture-required"));
    assert!(args.contains("--disk-cache-size=67108864"));
}

/// T36: tauri-plugin-updater adds our installer arguments (the `/D=` above) only to an existing
/// `plugins.updater.windows` section. Without it they are dropped silently, and an update on
/// another PC installs into that PC's folder instead of the drive.
#[test]
fn the_updater_config_keeps_our_installer_arguments() {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/tauri.conf.json")).unwrap();
    let config: serde_json::Value = serde_json::from_str(&text).unwrap();
    let windows = &config["plugins"]["updater"]["windows"];
    assert!(windows.is_object(), "plugins.updater.windows is missing: the updater would drop /D=");
    assert_eq!(windows["installMode"], "passive");
}
