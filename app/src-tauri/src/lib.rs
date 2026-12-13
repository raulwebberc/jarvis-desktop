//! Jarvis desktop app (macOS).
//!
//! - Starts Jarvis Core (and Ollama) by itself, so a double-click is all it takes.
//! - Lives in the menu bar; closing the window only hides it, so voice keeps working.
//! - ⌥Space anywhere summons Jarvis and starts listening (press again to hide).
//! - Desktop mode: Jarvis fills the screen behind all your windows, like a live wallpaper.

use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, LogicalSize, Manager, PhysicalPosition, PhysicalSize, RunEvent, WebviewWindow, WindowEvent};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

const CORE_PORT: u16 = 8765;
const OLLAMA_PORT: u16 = 11434;

/// The JARVIS folder (the git checkout). JARVIS_ROOT overrides; otherwise it's where this app was built from.
fn root() -> PathBuf {
    std::env::var_os("JARVIS_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")))
        .canonicalize()
        .unwrap_or_else(|_| dirs_home().join("JARVIS"))
}

fn dirs_home() -> PathBuf {
    PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| "/".into()))
}

/// Apps opened from Finder get a bare PATH; add the usual tool locations.
fn tool_path() -> String {
    let home = dirs_home();
    format!(
        "/opt/homebrew/bin:/usr/local/bin:{}/.local/bin:{}/.cargo/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        home.display(),
        home.display()
    )
}

fn http_ok(port: u16, path: &str) -> bool {
    let Ok(mut s) = TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_millis(400)) else {
        return false;
    };
    let _ = s.set_read_timeout(Some(Duration::from_secs(2)));
    if s.write_all(format!("GET {path} HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n").as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 16];
    matches!(s.read(&mut buf), Ok(n) if n >= 12 && &buf[9..12] == b"200")
}

/// Jarvis Core, if this app started it (so it's stopped when the app quits), and when.
struct CoreProc(Mutex<Option<(u32, std::time::Instant)>>);

const BOOT_GRACE: Duration = Duration::from_secs(90); // voice models can take a while to load

fn alive(pid: u32) -> bool {
    unsafe { libc::kill(pid as i32, 0) == 0 }
}

/// Keep Jarvis Core running for as long as the app is open: start it if it isn't up
/// (or if another copy, e.g. from jarvis.sh, was closed), and restart it if it dies.
fn watch_core(app: AppHandle) {
    loop {
        if !http_ok(CORE_PORT, "/health") {
            let booting = matches!(*app.state::<CoreProc>().0.lock().unwrap(),
                Some((pid, at)) if alive(pid) && at.elapsed() < BOOT_GRACE);
            if !booting {
                stop_core(&app); // a stuck copy of ours, if any
                start_core(&app);
            }
        }
        std::thread::sleep(Duration::from_secs(4));
    }
}

fn start_core(app: &AppHandle) {
    if http_ok(CORE_PORT, "/health") {
        return; // already running (e.g. started with jarvis.sh)
    }
    let root = root();
    let path = tool_path();
    if !http_ok(OLLAMA_PORT, "/api/version") {
        let _ = Command::new("brew").args(["services", "start", "ollama"]).env("PATH", &path).status();
    }
    let data = root.join("data");
    let _ = fs::create_dir_all(&data);
    let log = fs::OpenOptions::new().create(true).append(true).open(data.join("core.log"));
    let (out, err) = match log {
        Ok(f) => (Stdio::from(f.try_clone().unwrap()), Stdio::from(f)),
        Err(_) => (Stdio::null(), Stdio::null()),
    };
    use std::os::unix::process::CommandExt;
    match Command::new("uv")
        .args(["run", "--no-sync", "--extra", "full", "jarvis-core"]) // no network check on every start
        .current_dir(root.join("core"))
        .env("PATH", &path)
        .stdin(Stdio::null())
        .stdout(out)
        .stderr(err)
        .process_group(0) // its own group, so stopping it also stops Python under uv
        .spawn()
    {
        Ok(mut child) => {
            *app.state::<CoreProc>().0.lock().unwrap() = Some((child.id(), std::time::Instant::now()));
            std::thread::spawn(move || { let _ = child.wait(); }); // reap it when it exits
        }
        Err(e) => eprintln!("couldn't start Jarvis Core: {e}"),
    }
}

fn stop_core(app: &AppHandle) {
    if let Some((pid, _)) = app.state::<CoreProc>().0.lock().unwrap().take() {
        unsafe { libc::kill(-(pid as i32), libc::SIGTERM) };
    }
}

// ── window: show / hide / summon ─────────────────────────────────────────
fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

fn show(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

/// ⌥Space: bring Jarvis forward and start listening; if it's already in front, hide it.
fn summon(app: &AppHandle) {
    let Some(w) = main_window(app) else { return };
    let front = w.is_visible().unwrap_or(false) && w.is_focused().unwrap_or(false);
    if front && !desktop_on(app) {
        let _ = w.hide();
    } else {
        show(app);
        let _ = app.emit("jarvis://listen", ());
    }
}

// ── desktop mode ─────────────────────────────────────────────────────────
#[derive(Default)]
struct Desktop {
    on: bool,
    saved: Option<(PhysicalPosition<i32>, PhysicalSize<u32>)>,
}
struct DesktopState(Mutex<Desktop>);
struct DesktopItem(CheckMenuItem<tauri::Wry>);

fn desktop_on(app: &AppHandle) -> bool {
    app.state::<DesktopState>().0.lock().unwrap().on
}

fn prefs_file() -> PathBuf {
    root().join("data").join("app.json")
}

fn save_desktop_pref(on: bool) {
    let _ = fs::write(prefs_file(), format!("{{\"desktop_mode\": {on}}}\n"));
}

fn load_desktop_pref() -> bool {
    fs::read_to_string(prefs_file()).map(|s| s.contains("\"desktop_mode\": true")).unwrap_or(false)
}

fn apply_desktop(app: &AppHandle, on: bool) -> Result<(), String> {
    let w = main_window(app).ok_or("no window")?;
    let state = app.state::<DesktopState>();
    let mut d = state.0.lock().unwrap();
    if d.on == on {
        return Ok(());
    }
    let e = |x: tauri::Error| x.to_string();
    if on {
        d.saved = Some((w.outer_position().map_err(e)?, w.outer_size().map_err(e)?));
        let mon = w.current_monitor().map_err(e)?.or(w.primary_monitor().map_err(e)?).ok_or("no screen")?;
        let area = *mon.work_area(); // the screen minus the menu bar and Dock
        w.set_resizable(false).map_err(e)?;
        w.set_always_on_bottom(true).map_err(e)?;
        w.set_visible_on_all_workspaces(true).map_err(e)?;
        w.set_position(area.position).map_err(e)?;
        w.set_size(area.size).map_err(e)?;
    } else {
        w.set_always_on_bottom(false).map_err(e)?;
        w.set_visible_on_all_workspaces(false).map_err(e)?;
        w.set_resizable(true).map_err(e)?;
        match d.saved.take() {
            Some((pos, size)) => {
                w.set_size(size).map_err(e)?;
                w.set_position(pos).map_err(e)?;
            }
            None => {
                w.set_size(LogicalSize::new(1440.0, 900.0)).map_err(e)?;
                w.center().map_err(e)?;
            }
        }
    }
    let _ = w.show();
    d.on = on;
    drop(d);
    save_desktop_pref(on);
    let _ = app.state::<DesktopItem>().0.set_checked(on);
    let _ = app.emit("jarvis://desktop", on);
    Ok(())
}

#[tauri::command]
fn set_desktop_mode(app: AppHandle, on: bool) -> Result<bool, String> {
    apply_desktop(&app, on)?;
    Ok(on)
}

#[tauri::command]
fn get_desktop_mode(app: AppHandle) -> bool {
    desktop_on(&app)
}

/// Note a problem in data/app.log (the app has no console when opened from Finder).
fn app_log(msg: &str) {
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(root().join("data/app.log")) {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "{t} {msg}");
    }
}

/// Open a file or folder with macOS `open`; if that fails, fall back to the app's own opener.
fn open_with(app: &AppHandle, args: &[&str], path: PathBuf) {
    use tauri_plugin_opener::OpenerExt;
    let args: Vec<String> = args.iter().map(|a| a.to_string()).collect();
    let app = app.clone();
    std::thread::spawn(move || {
        let ok = match Command::new("/usr/bin/open").args(&args).arg(&path).output() {
            Ok(o) if o.status.success() => true,
            Ok(o) => { app_log(&format!("open {:?} {} failed: {}", args, path.display(), String::from_utf8_lossy(&o.stderr).trim())); false }
            Err(e) => { app_log(&format!("open {:?} {} couldn't run: {e}", args, path.display())); false }
        };
        if !ok {
            if let Err(e) = app.opener().open_path(path.to_string_lossy(), None::<&str>) {
                app_log(&format!("fallback open {} failed: {e}", path.display()));
            }
        }
    });
}

// ── menus: the menu-bar icon and the app menu share one set of actions ─────
struct LoginItem(CheckMenuItem<tauri::Wry>);

fn menu_action(app: &AppHandle, id: &str) {
    app_log(&format!("menu: {id}"));
    match id {
        "show" => show(app),
        "talk" => {
            show(app);
            let _ = app.emit("jarvis://listen", ());
        }
        "desktop" => {
            let _ = apply_desktop(app, !desktop_on(app));
        }
        "login" => {
            let al = app.autolaunch();
            let on = !al.is_enabled().unwrap_or(false);
            let _ = if on { al.enable() } else { al.disable() };
            let _ = app.state::<LoginItem>().0.set_checked(al.is_enabled().unwrap_or(false));
        }
        "restart" => {
            let app = app.clone();
            std::thread::spawn(move || {
                stop_core(&app); // the watcher starts a fresh one
                std::thread::sleep(Duration::from_secs(2));
                start_core(&app);
            });
        }
        "prefs" => open_prefs(app),
        "folder" => open_with(app, &[], root()),
        "log" => open_with(app, &["-a", "Console"], root().join("data/core.log")),
        "quit" => app.exit(0),
        _ => {}
    }
}

fn open_prefs(app: &AppHandle) {
    let f = root().join("PREFERENCES.md");
    if !f.exists() {
        let _ = fs::copy(root().join("PREFERENCES.example.md"), &f);
    }
    open_with(app, &["-a", "TextEdit"], f);
}

#[tauri::command]
fn edit_preferences(app: AppHandle) {
    open_prefs(&app);
}

fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let show_i = MenuItem::with_id(app, "show", "Show Jarvis", true, None::<&str>)?;
    let talk_i = MenuItem::with_id(app, "talk", "Talk to Jarvis   ⌥Space", true, None::<&str>)?;
    let desk_i = CheckMenuItem::with_id(app, "desktop", "Desktop mode", true, false, None::<&str>)?;
    let login_on = app.autolaunch().is_enabled().unwrap_or(false);
    let login_i = CheckMenuItem::with_id(app, "login", "Open at login", true, login_on, None::<&str>)?;
    let restart_i = MenuItem::with_id(app, "restart", "Restart Jarvis Core", true, None::<&str>)?;
    let prefs_i = MenuItem::with_id(app, "prefs", "Edit preferences…", true, None::<&str>)?;
    let folder_i = MenuItem::with_id(app, "folder", "Open Jarvis folder", true, None::<&str>)?;
    let log_i = MenuItem::with_id(app, "log", "Show Core log", true, None::<&str>)?;
    let quit_i = MenuItem::with_id(app, "quit", "Quit Jarvis", true, None::<&str>)?;
    let sep = || PredefinedMenuItem::separator(app);
    let menu = Menu::with_items(app, &[&show_i, &talk_i, &sep()?, &desk_i, &login_i, &sep()?, &prefs_i, &folder_i, &sep()?, &restart_i, &log_i, &sep()?, &quit_i])?;
    app.manage(DesktopItem(desk_i.clone()));
    app.manage(LoginItem(login_i.clone()));

    TrayIconBuilder::with_id("jarvis")
        .icon(tauri::image::Image::from_bytes(include_bytes!("../icons/tray.png"))?)
        .icon_as_template(true)
        .tooltip("Jarvis")
        .menu(&menu)
        .show_menu_on_left_click(true)
        .on_tray_icon_event(|_tray, ev| {
            if let tauri::tray::TrayIconEvent::Click { button, button_state, .. } = ev {
                app_log(&format!("tray click: {button:?} {button_state:?}"));
            }
        })
        .on_menu_event(|app, ev| menu_action(app, ev.id.as_ref()))
        .build(app)?;
    Ok(())
}

/// The normal macOS menu at the top of the screen while Jarvis is in front.
fn build_app_menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    use tauri::menu::{AboutMetadata, Submenu};
    let sep = || PredefinedMenuItem::separator(app);
    let jarvis = Submenu::with_items(app, "Jarvis", true, &[
        &PredefinedMenuItem::about(app, Some("About Jarvis"), Some(AboutMetadata::default()))?,
        &sep()?,
        &MenuItem::with_id(app, "m_prefs", "Edit Preferences…", true, Some("CmdOrCtrl+,"))?,
        &MenuItem::with_id(app, "m_folder", "Open Jarvis Folder", true, None::<&str>)?,
        &MenuItem::with_id(app, "m_desktop", "Toggle Desktop Mode", true, Some("CmdOrCtrl+Shift+D"))?,
        &MenuItem::with_id(app, "m_restart", "Restart Jarvis Core", true, None::<&str>)?,
        &MenuItem::with_id(app, "m_log", "Show Core Log", true, None::<&str>)?,
        &sep()?,
        &PredefinedMenuItem::hide(app, None)?,
        &PredefinedMenuItem::hide_others(app, None)?,
        &sep()?,
        &MenuItem::with_id(app, "m_quit", "Quit Jarvis", true, Some("CmdOrCtrl+Q"))?,
    ])?;
    let edit = Submenu::with_items(app, "Edit", true, &[
        &PredefinedMenuItem::undo(app, None)?, &PredefinedMenuItem::redo(app, None)?, &sep()?,
        &PredefinedMenuItem::cut(app, None)?, &PredefinedMenuItem::copy(app, None)?,
        &PredefinedMenuItem::paste(app, None)?, &PredefinedMenuItem::select_all(app, None)?,
    ])?;
    let window = Submenu::with_items(app, "Window", true, &[
        &PredefinedMenuItem::minimize(app, None)?, &PredefinedMenuItem::close_window(app, None)?,
    ])?;
    Menu::with_items(app, &[&jarvis, &edit, &window])
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let summon_key = Shortcut::new(Some(Modifiers::ALT), Code::Space);
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, None))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, sc, ev| {
                    if sc == &summon_key && ev.state() == ShortcutState::Pressed {
                        summon(app);
                    }
                })
                .build(),
        )
        .manage(CoreProc(Mutex::new(None)))
        .manage(DesktopState(Mutex::new(Desktop::default())))
        .invoke_handler(tauri::generate_handler![set_desktop_mode, get_desktop_mode, edit_preferences])
        .menu(|app| build_app_menu(app))
        .on_menu_event(|app, ev| {
            if let Some(id) = ev.id().as_ref().strip_prefix("m_") {
                menu_action(app, id); // app-menu items; the tray menu has its own handler
            }
        })
        .setup(move |app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || watch_core(handle)); // the UI shows "starting" until it's up
            build_tray(app.handle())?;
            if let Err(e) = app.global_shortcut().register(summon_key) {
                eprintln!("couldn't register ⌥Space: {e}"); // another app may already use it
            }
            if load_desktop_pref() {
                let h = app.handle().clone();
                let _ = apply_desktop(&h, true);
            }
            Ok(())
        })
        .on_window_event(|w, ev| {
            // Closing the window hides it: Jarvis keeps running in the menu bar (and keeps listening).
            if let WindowEvent::CloseRequested { api, .. } = ev {
                api.prevent_close();
                let _ = w.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building Jarvis");

    app.run(|app, ev| match ev {
        RunEvent::Reopen { .. } => show(app), // clicking the Dock icon
        RunEvent::Exit => stop_core(app),
        _ => {}
    });
}
