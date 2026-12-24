// The desktop app: a window round `panelwright serve`.
//
// The first time, it sets up a Python of its own in the app's data folder, with the Panelwright
// package and the exact libraries that came inside the app. Then it starts the server, which only
// this computer can reach, and shows its page. Nothing on that page can call into this program.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::webview::NewWindowResponse;
use tauri::{
    AppHandle, Emitter, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_updater::UpdaterExt;

const PYTHON: &str = "3.12";

#[derive(Default)]
struct Shared {
    server: Mutex<Option<Child>>,
    /// The page's title. It says when something is not saved, or pictures are being made.
    title: Mutex<String>,
}

fn why(e: impl std::fmt::Display) -> String {
    e.to_string()
}

fn command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut made = Command::new(program);
    // What an AppImage sets for itself would break another Python.
    if std::env::var_os("APPIMAGE").is_some() {
        made.env_remove("LD_LIBRARY_PATH");
    }
    for name in ["PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"] {
        made.env_remove(name);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        made.creation_flags(0x0800_0000); // no console window
    }
    made
}

/// uv comes inside the app, beside this program.
fn uv(home: &Path) -> Result<Command, String> {
    let here = std::env::current_exe().map_err(why)?;
    let name = format!("panelwright-uv{}", std::env::consts::EXE_SUFFIX);
    let mut made = command(here.with_file_name(name));
    made.env("UV_PYTHON_INSTALL_DIR", home.join("python"))
        .env("UV_NO_CONFIG", "1")
        .env("UV_LINK_MODE", "copy")
        .current_dir(home);
    Ok(made)
}

fn run(step: &mut Command) -> Result<(), String> {
    let done = step.output().map_err(why)?;
    if done.status.success() {
        return Ok(());
    }
    Err(String::from_utf8_lossy(&done.stderr).trim().to_string())
}

fn python(runtime: &Path) -> PathBuf {
    if cfg!(windows) {
        runtime.join("Scripts").join("python.exe")
    } else {
        runtime.join("bin").join("python")
    }
}

/// Whether a set-up was finished. Its marker is written last, so one cut short does not count.
fn finished(runtime: &Path) -> bool {
    runtime.join("build-id").exists() && python(runtime).exists()
}

/// Every set-up there is, finished or not.
fn runtimes(home: &Path) -> Vec<PathBuf> {
    let Ok(found) = fs::read_dir(home) else {
        return Vec::new();
    };
    found
        .flatten()
        .filter(|f| f.file_name().to_string_lossy().starts_with("runtime"))
        .map(|f| f.path())
        .collect()
}

/// Set up Python the first time, and again when the app is a new version. Each version has a folder
/// of its own, so the last one still works if this fails. Returns the folder.
fn set_up(app: &AppHandle, home: &Path) -> Result<PathBuf, String> {
    let parts = app.path().resource_dir().map_err(why)?.join("parts");
    let wanted = fs::read_to_string(parts.join("build-id")).map_err(why)?;
    let short: String = wanted.chars().take(12).collect();
    let runtime = home.join(format!("runtime-{short}"));
    if finished(&runtime) {
        return Ok(runtime);
    }
    let wheel = fs::read_dir(&parts)
        .map_err(why)?
        .flatten()
        .map(|f| f.path())
        .find(|p| p.extension().is_some_and(|e| e == "whl"))
        .ok_or("Panelwright's own package is missing. Install the app again.")?;

    let _ = app.emit("status", "Getting a Python for Panelwright to use…");
    run(uv(home)?
        .args(["venv", "--clear", "--managed-python", "--python", PYTHON])
        .arg(&runtime))?;
    let _ = app.emit("status", "Getting the libraries it needs…");
    run(uv(home)?
        .args(["pip", "install", "--require-hashes", "--python"])
        .arg(python(&runtime))
        .arg("-r")
        .arg(parts.join("requirements.txt")))?;
    let _ = app.emit("status", "Almost ready…");
    run(uv(home)?
        .args(["pip", "install", "--no-deps", "--offline", "--python"])
        .arg(python(&runtime))
        .arg(wheel))?;
    fs::write(runtime.join("build-id"), wanted).map_err(why)?;
    Ok(runtime)
}

/// Start the server, and wait for it to say where it is.
fn serve(app: &AppHandle, home: &Path, python: &Path) -> Result<Url, String> {
    stop(app);
    let log = home.join("server.log");
    let mut child = command(python)
        .args([
            "-I",
            "-X",
            "utf8", // as an option, since -I ignores PYTHONUTF8
            "-m",
            "panelwright",
            "serve",
            "--no-open",
            "--until-closed",
        ])
        .current_dir(home) // where there is no comic, so it opens on the start screen
        .stdin(Stdio::piped()) // the server stops when this closes, even if this program crashes
        .stdout(Stdio::piped())
        .stderr(File::create(&log).map_err(why)?)
        .spawn()
        .map_err(why)?;
    let mut lines = BufReader::new(child.stdout.take().expect("it is piped")).lines();
    *app.state::<Shared>().server.lock().unwrap() = Some(child);
    let said = lines.by_ref().map_while(Result::ok).find_map(|line| {
        let start = line.find("http://127.0.0.1:")?;
        Url::parse(line[start..].split_whitespace().next()?).ok()
    });
    let Some(url) = said else {
        let told = fs::read_to_string(&log).unwrap_or_default();
        let last: Vec<&str> = told.lines().rev().take(12).collect();
        return Err(last.into_iter().rev().collect::<Vec<_>>().join("\n"));
    };
    std::thread::spawn(move || lines.for_each(drop)); // so that it never waits to be read

    let address = format!("127.0.0.1:{}", url.port().unwrap_or(80));
    let until = Instant::now() + Duration::from_secs(60);
    while TcpStream::connect(&address).is_err() {
        if Instant::now() > until {
            return Err(format!("It did not answer. See {}", log.display()));
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    Ok(url)
}

fn stop(app: &AppHandle) {
    let Some(mut child) = app.state::<Shared>().server.lock().unwrap().take() else {
        return;
    };
    drop(child.stdin.take()); // it stops by itself
    let until = Instant::now() + Duration::from_secs(2);
    while Instant::now() < until {
        if !matches!(child.try_wait(), Ok(None)) {
            return;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    let _ = child.kill();
    let _ = child.wait();
}

#[tauri::command]
async fn start(app: AppHandle) -> Result<String, String> {
    let handle = app.clone();
    let url = tauri::async_runtime::spawn_blocking(move || {
        let home = handle.path().app_local_data_dir().map_err(why)?;
        fs::create_dir_all(&home).map_err(why)?;
        let (runtime, problem) = match set_up(&handle, &home) {
            Ok(runtime) => (runtime, None),
            // Such as after an update, with no internet. The next start tries again.
            Err(e) => match runtimes(&home).into_iter().find(|r| finished(r)) {
                Some(last) => (last, Some(e)),
                None => return Err(e),
            },
        };
        let url = serve(&handle, &home, &python(&runtime))?;
        if problem.is_none() {
            for old in runtimes(&home).iter().filter(|r| **r != runtime) {
                let _ = fs::remove_dir_all(old);
            }
        }
        Ok::<_, String>((url, problem))
    })
    .await
    .map_err(why)??;
    let (url, problem) = url;
    if let Some(e) = problem {
        let text = format!(
            "Panelwright is using the version you had before. Connect to the internet, then close \
             it and open it again to finish.\n\n{e}"
        );
        let ok = MessageDialogButtons::Ok;
        ask(&app, "The update is not finished", &text, ok, |_| {});
    }
    tauri::async_runtime::spawn(offer_update(app));
    // The first screen goes there itself. If this did it, the page would change before it had its
    // answer, and Tauri would then call this a second time.
    Ok(url.into())
}

/// A question on Panelwright's window. The first button is the one that Return presses.
fn ask(
    app: &AppHandle,
    title: &str,
    text: &str,
    buttons: MessageDialogButtons,
    then: impl FnOnce(bool) + Send + 'static,
) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    app.dialog()
        .message(text)
        .title(title)
        .parent(&window)
        .kind(MessageDialogKind::Warning)
        .buttons(buttons)
        .show(then);
}

/// Say so when there is a newer version. Says nothing when there is not, or when offline.
async fn offer_update(app: AppHandle) {
    let Ok(updater) = app.updater() else { return };
    let Ok(Some(update)) = updater.check().await else {
        return;
    };
    let text = format!(
        "Panelwright {} is ready to install. You have {}.\n\n\
         It closes and opens again, so save what you are doing first.",
        update.version, update.current_version
    );
    let asked = app.clone();
    let buttons = MessageDialogButtons::OkCancelCustom("Install".into(), "Not now".into());
    ask(&app, "A new version", &text, buttons, move |yes| {
        if !yes {
            return;
        }
        tauri::async_runtime::spawn(async move {
            // The server runs until the whole update is here, so a lost connection costs nothing.
            let data = match update.download(|_, _| {}, || {}).await {
                Ok(data) => data,
                Err(e) => {
                    return ask(
                        &asked,
                        "The new version could not be downloaded",
                        &format!("{e}\n\nYou can carry on with the one you have."),
                        MessageDialogButtons::Ok,
                        |_| {},
                    )
                }
            };
            stop(&asked);
            match update.install(data) {
                Ok(()) => asked.restart(),
                Err(e) => ask(
                    &asked,
                    "The new version could not be installed",
                    &format!("{e}\n\nClose Panelwright and open it again."),
                    MessageDialogButtons::Ok,
                    |_| {},
                ),
            }
        });
    });
}

/// Quit, but ask first when something would be lost.
fn quit(app: &AppHandle) {
    let title = app.state::<Shared>().title.lock().unwrap().clone();
    let lost = if title.starts_with('•') {
        "Some of what you typed is not saved."
    } else if title.starts_with("Making pictures") {
        "Pictures are still being made. They will stop."
    } else {
        return app.exit(0);
    };
    let asked = app.clone();
    let buttons =
        MessageDialogButtons::OkCancelCustom("Keep it open".into(), "Close anyway".into());
    ask(app, "Close Panelwright?", lost, buttons, move |keep| {
        if !keep {
            asked.exit(0);
        }
    });
}

/// The usual menus, with a Quit that asks first.
fn menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let quit = MenuItem::with_id(app, "quit", "Quit Panelwright", true, Some("CmdOrCtrl+Q"))?;
    let line = || PredefinedMenuItem::separator(app);
    let first = Submenu::with_items(
        app,
        "Panelwright",
        true,
        &[
            &PredefinedMenuItem::about(app, None, None)?,
            &line()?,
            #[cfg(target_os = "macos")]
            &PredefinedMenuItem::hide(app, None)?,
            #[cfg(target_os = "macos")]
            &PredefinedMenuItem::hide_others(app, None)?,
            #[cfg(target_os = "macos")]
            &line()?,
            &quit,
        ],
    )?;
    let edit = Submenu::with_items(
        app,
        "Edit",
        true,
        &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &line()?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
        ],
    )?;
    let window = Submenu::with_items(
        app,
        "Window",
        true,
        &[
            &PredefinedMenuItem::minimize(app, None)?,
            &PredefinedMenuItem::fullscreen(app, None)?,
        ],
    )?;
    Menu::with_items(app, &[&first, &edit, &window])
}

/// Only the first screen and Panelwright's page are shown in the window.
fn ours(url: &Url) -> bool {
    url.scheme() == "tauri" || matches!(url.host_str(), Some("127.0.0.1" | "tauri.localhost"))
}

fn open_outside(url: &Url) {
    if matches!(url.scheme(), "http" | "https") {
        let _ = tauri_plugin_opener::open_url(url.as_str(), None::<&str>);
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(Shared::default())
        .invoke_handler(tauri::generate_handler![start])
        .menu(menu)
        .on_menu_event(|app, event| {
            if event.id() == "quit" {
                quit(app);
            }
        })
        .setup(|app| {
            let handle = app.handle().clone();
            WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .title("Panelwright")
                .inner_size(1360.0, 920.0)
                .min_inner_size(760.0, 560.0)
                .on_navigation(|url| {
                    if !ours(url) {
                        open_outside(url);
                    }
                    ours(url)
                })
                // PDFs and records open in the person's browser, which can also print them.
                .on_new_window(|url, _| {
                    open_outside(&url);
                    NewWindowResponse::Deny
                })
                .on_document_title_changed(move |_, title| {
                    *handle.state::<Shared>().title.lock().unwrap() = title;
                })
                .build()?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                quit(window.app_handle());
            }
        })
        .build(tauri::generate_context!())
        .expect("Panelwright could not start")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop(app);
            }
        });
}
