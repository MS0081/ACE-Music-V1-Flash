#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! A small native shell around the same page served to browser users.
mod audio_catalog;
mod audio_engine;
mod audio_models;
mod download;
mod launch;
mod menu_text;
mod models;
mod update;

use launch::{Launcher, Progress};
use menu_text::Current;
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use tauri::{
    AppHandle, Manager, WebviewUrl, WebviewWindowBuilder,
    menu::{Menu, MenuItem, PredefinedMenuItem, Submenu},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

#[tauri::command]
fn begin_setup(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<Launcher>>,
) -> Result<(), String> {
    require_launcher(&window)?;
    state.start();
    Ok(())
}

#[tauri::command]
fn setup_status(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<Launcher>>,
) -> Result<Progress, String> {
    require_launcher(&window)?;
    Ok(state.progress.lock().unwrap().clone())
}

/// Open the music page. A language chosen on the setup page since the page last opened is
/// handed to it, and the page keeps it as its own choice.
#[tauri::command]
fn open_studio(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<Launcher>>,
    language: Option<String>,
) -> Result<(), String> {
    require_launcher(&window)?;
    if !state.progress.lock().unwrap().ready {
        return Err("Service is not ready".into());
    }
    // The page shows the desktop's own settings when it knows it is in the desktop.
    let mut url = state.url.clone();
    url.query_pairs_mut()
        .append_pair("client", "desktop")
        .append_pair("save_inputs", "1");
    if let Some(language) = language.filter(|code| menu_text::supported(code)) {
        url.query_pairs_mut().append_pair("lang", &language);
    }
    window.navigate(url).map_err(|error| error.to_string())
}

/// The language chosen on the setup page: saved for the next start, and the native menus and
/// dialogs switch to it now.
#[tauri::command]
fn set_language(
    window: tauri::WebviewWindow,
    app: AppHandle,
    language: String,
) -> Result<(), String> {
    require_launcher(&window)?;
    if !menu_text::supported(&language) {
        return Err(format!("Unknown language {language}"));
    }
    acemusic::settings::merge(&serde_json::json!({ menu_text::SETTING: language }))
        .map_err(|error| error.to_string())?;
    let labels = menu_text::for_languages([language]);
    build_menus(&app, &labels).map_err(|error| error.to_string())?;
    *app.state::<Current>().0.lock().unwrap() = labels;
    Ok(())
}

/// The application menu and the tray menu, in the given labels. Their item ids stay the same,
/// so rebuilding them for another language keeps the handlers in `on_menu_event`.
fn build_menus(app: &AppHandle, labels: &HashMap<String, String>) -> tauri::Result<()> {
    let stop = MenuItem::with_id(app, "stop", &labels["stop"], true, Some("CmdOrCtrl+Q"))?;
    let reconnect = MenuItem::with_id(app, "reconnect", &labels["reconnect"], true, None::<&str>)?;
    let reveal = MenuItem::with_id(app, "reveal", &labels["reveal"], true, None::<&str>)?;
    let setup = MenuItem::with_id(app, "setup", &labels["setup"], true, None::<&str>)?;
    let updates = MenuItem::with_id(
        app,
        "check-updates",
        &labels["check_updates"],
        true,
        None::<&str>,
    )?;
    let application = Submenu::with_items(
        app,
        "M1-Music",
        true,
        &[&updates, &setup, &reconnect, &reveal, &stop],
    )?;
    // Native Edit items supply the standard macOS copy/paste shortcuts.
    let edit = Submenu::with_items(
        app,
        &labels["edit"],
        true,
        &[
            &PredefinedMenuItem::undo(app, Some(&labels["undo"]))?,
            &PredefinedMenuItem::redo(app, Some(&labels["redo"]))?,
            &PredefinedMenuItem::cut(app, Some(&labels["cut"]))?,
            &PredefinedMenuItem::copy(app, Some(&labels["copy"]))?,
            &PredefinedMenuItem::paste(app, Some(&labels["paste"]))?,
            &PredefinedMenuItem::select_all(app, Some(&labels["select_all"]))?,
        ],
    )?;
    app.set_menu(Menu::with_items(app, &[&application, &edit])?)?;
    // The tray icon's menu shows the window or quits. Its items are handled with the
    // application menu's.
    let tray_menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "show", &labels["show"], true, None::<&str>)?,
            &MenuItem::with_id(
                app,
                "tray-check-updates",
                &labels["check_updates"],
                true,
                None::<&str>,
            )?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "tray-stop", &labels["stop"], true, None::<&str>)?,
        ],
    )?;
    if let Some(tray) = app.tray_by_id("main") {
        tray.set_menu(Some(tray_menu))?;
    }
    Ok(())
}

/// Carry only known selections to Setup. The user still reviews the plan and starts the download.
fn setup_target(url: &tauri::Url) -> String {
    let choices: HashMap<_, _> = url.query_pairs().into_owned().collect();
    if let Some(task) = choices.get("task")
        && matches!(task.as_str(), "music" | "tts" | "sfx")
    {
        return format!("?task={task}#models");
    }
    if let (Some(lm), Some(dit)) = (choices.get("step_lm"), choices.get("step_dit"))
        && acemusic::addons::Step15::new(lm, &[dit]).is_ok()
    {
        let vae = choices
            .get("step_vae")
            .map(String::as_str)
            .filter(|name| acemusic::addons::STEP_VAES.contains(name))
            .unwrap_or(acemusic::addons::DEFAULT_VAE);
        return format!("?step_lm={lm}&step_dit={dit}&step_vae={vae}#models");
    }
    if let Some(model) = choices.get("add")
        && matches!(model.as_str(), "flash" | "yue2" | "step10" | "sheet")
    {
        return format!("?add={model}#models");
    }
    "#models".into()
}

/// Bring the window back, from the tray or a second launch.
fn open_launcher(app: &AppHandle, fragment: &str) {
    if let Some(window) = app.get_webview_window("main") {
        let origin = "tauri://localhost";
        let url = format!("{origin}/index.html{fragment}");
        let _ = window.navigate(url.parse().expect("static launcher URL"));
    }
}

fn show_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn finish_exit(launcher: &Launcher, downloads: &models::Downloads) -> anyhow::Result<()> {
    launcher.finish_exit(|| {
        downloads.stop_for_exit()?;
        launcher.stop_for_exit()
    })
}

/// All normal exit paths stop the M1-Music service before quitting. On error
/// keep the client open so the user can retry instead of leaving a silent daemon.
fn leave(app: &AppHandle) {
    let launcher = Arc::clone(app.state::<Arc<Launcher>>().inner());
    if !launcher.begin_exit() {
        return;
    }
    let downloads = Arc::clone(app.state::<Arc<models::Downloads>>().inner());
    downloads.stop();
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
    let app = app.clone();
    std::thread::spawn(move || match finish_exit(&launcher, &downloads) {
        Ok(()) => app.exit(0),
        Err(error) => {
            downloads.cancel_exit();
            launcher.cancel_exit();
            show_window(&app);
            let text = app
                .state::<Current>()
                .text("stop_failed", &format!("{error:#}"));
            app.dialog().message(text).title("M1-Music").blocking_show();
        }
    });
}

/// The computer, the recommended configuration and what is saved, for the setup page.
#[tauri::command]
fn onboarding_state(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<Launcher>>,
) -> Result<serde_json::Value, String> {
    require_launcher(&window)?;
    // Another program on the port is reported when the service is started, not here.
    Ok(launch::onboarding(state.probe().unwrap_or(false)))
}

/// What a models folder holds, and what would be loaded for a wanted precision.
#[tauri::command]
fn inspect_models(
    window: tauri::WebviewWindow,
    path: String,
    precision: Option<String>,
) -> Result<serde_json::Value, String> {
    require_launcher(&window)?;
    let root = std::path::Path::new(path.trim());
    let mut result = serde_json::json!(acemusic::models::inspect(
        root,
        precision
            .as_deref()
            .and_then(acemusic::plan::Precision::parse),
    ));
    result["audiocpp"] = serde_json::json!(audio_models::installed(root));
    result["audio_engine_ready"] = serde_json::json!(audio_engine::ready());
    Ok(result)
}

/// The native folder dialog. Async: the dialog must not block the window's thread.
#[tauri::command]
async fn pick_folder(
    window: tauri::WebviewWindow,
    app: tauri::AppHandle,
) -> Result<Option<String>, String> {
    require_launcher(&window)?;
    Ok(app
        .dialog()
        .file()
        .blocking_pick_folder()
        .and_then(|folder| folder.into_path().ok())
        .map(|folder| folder.to_string_lossy().into_owned()))
}

/// What a model download would fetch for this computer, and how much of it is missing.
/// Async: the hub is asked over the network.
#[tauri::command]
async fn models_offer(
    window: tauri::WebviewWindow,
    request: models::Request,
) -> Result<serde_json::Value, serde_json::Value> {
    let other = |message: String| serde_json::json!({"kind": "other", "message": message});
    require_launcher(&window).map_err(other)?;
    tauri::async_runtime::spawn_blocking(move || models::offer(&request))
        .await
        .map_err(|error| other(error.to_string()))?
        .map_err(|error| models::failure(&error))
}

#[tauri::command]
fn download_models(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<models::Downloads>>,
    request: models::Request,
) -> Result<(), String> {
    require_launcher(&window)?;
    state.start(request);
    Ok(())
}

#[tauri::command]
fn download_status(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<models::Downloads>>,
) -> Result<models::Status, String> {
    require_launcher(&window)?;
    Ok(state.status.lock().unwrap().clone())
}

#[tauri::command]
fn stop_download(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<models::Downloads>>,
) -> Result<(), String> {
    require_launcher(&window)?;
    state.stop();
    Ok(())
}

/// Save the setup page's choices, then (re)start the service with them.
#[tauri::command]
fn apply_setup(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Arc<Launcher>>,
    models: Option<String>,
    launch: serde_json::Value,
    sheetsage2: bool,
) -> Result<(), String> {
    require_launcher(&window)?;
    launch::save_setup(models.as_deref(), &launch, sheetsage2)
        .map_err(|error| format!("{error:#}"))?;
    state.restart();
    Ok(())
}

/// App-defined commands also check the caller, independently of plugin permissions.
/// The HTTP music page keeps using its existing API and has no setup/native bridge.
fn require_launcher(window: &tauri::WebviewWindow) -> Result<(), String> {
    let url = window.url().map_err(|error| error.to_string())?;
    if window.label() == "main"
        && (url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost"))
    {
        Ok(())
    } else {
        Err("This action is only available from the bundled setup page".into())
    }
}

fn main() {
    if let Err(error) = acemusic::m1_paths::prepare_data_root() {
        eprintln!("M1-Music cannot start: {error:#}");
        std::process::exit(1);
    }
    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            show_window(app)
        }))
        .plugin(tauri_plugin_dialog::init());
    // Never register the installer plugin before M1-Music's signing key is ready.
    let builder = if acemusic::update::READY {
        builder.plugin(tauri_plugin_updater::Builder::new().build())
    } else {
        builder
    };
    builder
        // The plugin's own link script would hand a target="_blank" click to IPC, which the
        // served music page may not use (it has no IPC permissions), so the click was dropped.
        // Without it the click reaches on_navigation below, which opens the system browser.
        .plugin(
            tauri_plugin_opener::Builder::new()
                .open_js_links_on_click(false)
                .build(),
        )
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                // On macOS, destroying the last window can leave an invisible
                // single-instance app: the window is hidden or the client exits.
                api.prevent_close();
                leave(window.app_handle());
            }
        })
        .invoke_handler(tauri::generate_handler![
            begin_setup,
            setup_status,
            open_studio,
            set_language,
            onboarding_state,
            inspect_models,
            pick_folder,
            apply_setup,
            models_offer,
            download_models,
            download_status,
            stop_download
        ])
        .setup(|app| {
            let launcher = Arc::new(Launcher::new()?);
            let origin = launcher.url.origin();
            app.manage(launcher);
            app.manage(download::LastDownload::default());
            app.manage(update::Pending::default());
            app.manage(Arc::new(models::Downloads::default()));
            // The language chosen on the setup page, else the system's.
            let saved = acemusic::settings::read()[menu_text::SETTING]
                .as_str()
                .map(str::to_owned);
            let labels =
                menu_text::for_languages(saved.into_iter().chain(sys_locale::get_locales()));
            // The tray icon: a click shows the window, its menu (from build_menus) shows it
            // or quits.
            let mut tray = TrayIconBuilder::with_id("main")
                .tooltip("M1-Music")
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_window(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            build_menus(app.handle(), &labels)?;
            app.manage(Current(Mutex::new(labels)));
            let handle = app.handle().clone();
            let downloads = app.handle().clone();
            let exports = downloads.clone();
            let download_origin = origin.clone();
            let links = app.handle().clone();
            let setup = app.handle().clone();
            let updates = app.handle().clone();
            // Explicit isolated acceptance only: report layout/initialization facts,
            // never song data, prompts, credentials or arbitrary page contents.
            let probe_origin = origin.clone();
            let probe = std::env::var_os("M1_MUSIC_DATA_DIR").is_some()
                && std::env::var("M1_MUSIC_GUI_PROBE").as_deref() == Ok("1");
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("M1-Music")
                .inner_size(1280.0, 850.0)
                .min_inner_size(800.0, 600.0)
                // Tauri's native drop handler claims every drag over the window, so the
                // page never sees dragover/drop (a library song into the reference slot).
                // The shell does not use native file drops.
                .disable_drag_drop_handler()
                .on_page_load(move |window, payload| {
                    if !probe || payload.url().origin() != probe_origin
                        || !matches!(payload.event(), tauri::webview::PageLoadEvent::Finished)
                    {
                        return;
                    }
                    std::thread::spawn(move || {
                        std::thread::sleep(std::time::Duration::from_secs(3));
                        eprintln!(
                            "M1_GUI_NATIVE visible={:?} focused={:?}",
                            window.is_visible(), window.is_focused()
                        );
                        let result = window.eval_with_callback(
                            r##"(() => {
                                const visible = (selector) => {
                                    const el = document.querySelector(selector);
                                    if (!el) return false;
                                    const r = el.getBoundingClientRect();
                                    const s = getComputedStyle(el);
                                    return r.width > 0 && r.height > 0 &&
                                        s.display !== "none" && s.visibility !== "hidden";
                                };
                                return {
                                    ready: document.readyState,
                                    visibility: document.visibilityState,
                                    width: innerWidth, height: innerHeight,
                                    studio: visible("main.shell"),
                                    header: visible("header.top"),
                                    generate: visible("#generate"),
                                    attribution: visible("a.online"),
                                    languageOptions: document.querySelector("#language")?.options.length ?? 0,
                                    modelState: document.querySelector("#model-chip")?.dataset.state ?? null,
                                };
                            })()"##,
                            |result| eprintln!("M1_GUI_LAYOUT {result}"),
                        );
                        if let Err(error) = result {
                            eprintln!("M1_GUI_LAYOUT_ERROR {error}");
                        }
                    });
                })
                .on_navigation(move |url| {
                    // The service encodes audio before returning any headers. Stop the
                    // navigation here so a cancelled Save As never starts an export.
                    if let Some((source, name)) = download::audio_export(url, &origin) {
                        download::save(exports.clone(), download::Source::Service(source), name);
                        return false;
                    }
                    if url.origin() == origin && url.path() == download::INPUTS_PATH {
                        if let Some((source, name)) = download::inputs_export(url, &origin) {
                            download::save(exports.clone(), source, name);
                        }
                        return false;
                    }
                    // The HTTP page can navigate back to setup. Only the bundled
                    // launcher may call native download or installation commands.
                    if url.origin() == origin && url.path() == "/__desktop/setup" {
                        let app = setup.clone();
                        let target = setup_target(url);
                        let _ = setup.run_on_main_thread(move || open_launcher(&app, &target));
                        return false;
                    }
                    // "Check now" in the music page's settings: the client checks, the page
                    // stays where it is.
                    if url.origin() == origin && url.path() == update::PAGE_REQUEST {
                        update::check(&updates, update::Trigger::Asked);
                        return false;
                    }
                    // Local launcher origins differ between Tauri platforms. Only
                    // the configured music service may replace the launcher page.
                    if url.origin() == origin
                        || matches!(url.scheme(), "tauri" | "about")
                        || matches!(url.host_str(), Some("tauri.localhost"))
                    {
                        return true;
                    }
                    if matches!(url.scheme(), "http" | "https") {
                        let _ = handle.opener().open_url(url.as_str(), None::<&str>);
                    }
                    false
                })
                .on_new_window(move |url, _| {
                    if matches!(url.scheme(), "http" | "https") {
                        let _ = links.opener().open_url(url.as_str(), None::<&str>);
                    }
                    tauri::webview::NewWindowResponse::Deny
                })
                .on_download(move |_webview, event| match event {
                    tauri::webview::DownloadEvent::Requested { url, destination } => {
                        if url.origin() != download_origin {
                            return false;
                        }
                        // A page from an older service may still create blob links.
                        // Only the originating WebView can read their contents.
                        if url.scheme() == "blob" {
                            return true;
                        }
                        let name = destination
                            .file_name()
                            .and_then(|s| s.to_str())
                            .unwrap_or("download");
                        // The WebView callback may run on the UI thread. Cancel
                        // its download and save through a worker after Save As.
                        download::save(
                            downloads.clone(),
                            download::Source::Service(url),
                            name.to_owned(),
                        );
                        false
                    }
                    tauri::webview::DownloadEvent::Finished { .. } => true,
                    _ => true,
                })
                .build()?;
            update::watch(app.handle());
            Ok(())
        })
        .on_menu_event(|app, event| match event.id().as_ref() {
            "reveal" => {
                if let Some(path) = app
                    .state::<download::LastDownload>()
                    .0
                    .lock()
                    .unwrap()
                    .as_ref()
                {
                    let _ = app.opener().reveal_item_in_dir(path);
                }
            }
            // "#setup" opens the setup steps even when setup was completed before.
            id @ ("reconnect" | "setup") => {
                open_launcher(app, if id == "setup" { "#setup" } else { "" });
            }
            "show" => show_window(app),
            "check-updates" | "tray-check-updates" => {
                show_window(app);
                update::check(app, update::Trigger::Asked);
            }
            "stop" | "tray-stop" => leave(app),
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("Could not start M1-Music desktop")
        .run(|app, event| {
            match event {
                // Native Quit (e.g. from the Dock) has no explicit exit code.
                // The programmatic exit after successful cleanup has a code.
                tauri::RunEvent::ExitRequested {
                    code: None, api, ..
                } => {
                    api.prevent_exit();
                    leave(app);
                }
                tauri::RunEvent::Exit => {
                    // AppKit's applicationWillTerminate can emit Exit directly,
                    // without ExitRequested (e.g. the Dock or native termination).
                    // Do the same bounded cleanup before the event loop is destroyed.
                    let launcher = app.state::<Arc<Launcher>>();
                    let downloads = app.state::<Arc<models::Downloads>>();
                    match finish_exit(&launcher, &downloads) {
                        Ok(()) => update::install_on_exit(app),
                        Err(error) => eprintln!("M1-Music exit cleanup failed: {error:#}"),
                    }
                }
                _ => {}
            }
        });
}
