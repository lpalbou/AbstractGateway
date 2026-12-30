//! abstractgateway-console — a keyboard-first terminal wizard to
//! configure AbstractGateway (connection, providers, multimodal
//! capability routes, users & entities), rendered by AbstractTUI
//! against the gateway's existing admin HTTP API.
//!
//! Screens 9 (Models) and 0 (Engines) are AbstractCore's shared screens
//! from the `abstractcore-console` crate, answered by
//! [`transport_http::HttpTransport`] over the gateway's
//! `/api/gateway/models/*` and `/engines/*` mirrors.
//!
//! Architecture: the UI thread owns all signals; one worker thread owns
//! the HTTP client (and publishes the verified one to the shared
//! screens' own worker through a [`transport_http::ClientSlot`]). Commands cross via mpsc, results come back as
//! closures posted through `WakeHandle` (the engine's live-data law).

pub mod api;
/// The one table of local audio players (sandbox playback, auditions).
pub mod audio;
pub mod health;
/// The About facts: the vendored AbstractFramework identity descriptor.
pub mod identity;
pub mod localtime;
/// Where is the gateway: flag > ABSTRACTGATEWAY_URL > the local gateway
/// pointer (~/.abstractframework/gateway.json) > http://127.0.0.1:8080.
pub mod pointer;
/// The one query language every search box speaks (substring, or glob).
pub mod query;
pub mod store;
/// The shared Models/Engines screens' transport over the gateway API.
pub mod transport_http;
pub mod ui;
pub mod worker;

use std::cell::RefCell;
use std::rc::Rc;
use std::sync::mpsc;

use abstracttui::prelude::*;

use store::Store;
use ui::{Ctx, UiState};

const HELP: &str = "\
abstractgateway-console — configure an AbstractGateway from the terminal

USAGE:
  abstractgateway-console [--gateway-url URL] [--token <token>]
                          [--wizard|--browse] [--theme ID]

OPTIONS:
  --gateway-url URL
                 the gateway's base URL; --url is an alias. Without it:
                 $ABSTRACTGATEWAY_URL (legacy alias), else the address this
                 computer's gateway records in
                 ~/.abstractframework/gateway.json, else
                 http://127.0.0.1:8080
  --token <token>
                 your token: the admin token `abstractgateway serve`
                 prints at start, or a user token from Users
  --wizard       start in the setup guide (wizard), whatever the
                 gateway's first-run state
  --browse       start in browse mode (tabs, no step gating)
                 Neither flag: the guide opens while the gateway's first
                 run is not completed (GET /host/first-run, admins only,
                 like the web console), browse mode otherwise.
  --theme ID     theme id: gateway-dark (default), gateway-light, or any
                 of abstracttui's 31 built-in themes (abstract-graphite,
                 abstract-oxford, abstract-pine, abstract-porcelain,
                 abstract-sage, …)
  -h, --help     this help
  --version      print the version
  --about        print About (this console, AbstractFramework, the
                 gateway's versions from GET /api/gateway/about at
                 --gateway-url)

MOUSE: click a tab, a button, a toggle or a row; hover a button for
      what it does; wheel scrolls lists.

KEYS: Tab focus · Enter activate · Ctrl+K command palette ·
      Ctrl+N next step · Ctrl+P / Esc back
      (in a text field Esc first releases the caret) ·
      ← / → previous/next screen (outside text fields) ·
      ] / [ next/back (outside text fields) ·
      1-9, 0, V H T N S I screens (browse) ·
      Ctrl+G setup guide (browse: reopen; guide: go to any step, leave,
      or Skip setup) ·
      r refresh · F1 About · ? keys · Ctrl+T light/dark · F2 docs assistant (signed in) ·
      F3 gateway host (switches Workflows paused and Start at login;
      restart, quit, update) ·
      Ctrl+L repaint · q / Ctrl+C quit

SCREENS (click one in the rail or the tab strip, or press its key):
  1 Connection (sign in to the gateway)
  ACCOUNTS  2 Accounts (users and entities in one table)
  WORK      3 Workflows · V Triggers (mailboxes, feeds and webhooks that
            can start your automations) · 4 Skills & MCP · 5 Runtimes ·
            6 Apps (browser apps, the desktop Assistant, Node.js)
  MODELS    7 Providers (local engines and remote providers) ·
            8 OpenAI API · 9 Models (browse, download, delete models on
            the gateway host) · 0 Multimodal (which model serves which
            modality)
  SYSTEM    H Resources · T Sandbox · N Network (who can reach the
            gateway)
  S Setup (runs the setup guide again) · I About

Each screen's own keys: press ? on it (the status bar shows the first
ones; every key also has a button).

SETUP GUIDE (the web console's first-run guide on seven screens here,
through the same gateway routes; the terminal signs in first):
  Connection → Setup → Providers (engines) → Multimodal (recommended
  plan: apply, download all) → Models → Apps → Sandbox (Finish or Skip
  setup: POST /host/first-run, verified by a GET)
";

struct Args {
    url: String,
    token: String,
    /// `--token-file PATH`: the path given (the token itself is read
    /// into `token` by [`parse_args`]).
    token_file: Option<String>,
    /// `Some` = --wizard / --browse given (forced); `None` = decided by
    /// the gateway's first-run state at connect.
    wizard: Option<bool>,
    theme: Option<String>,
    about: bool,
}

fn parse_args(argv: &[String]) -> Result<Option<Args>, String> {
    let mut url = String::new();
    let mut token = String::new();
    let mut token_flag = false;
    let mut token_file: Option<String> = None;
    let mut wizard = None;
    let mut theme = None;
    let mut about = false;
    let mut it = argv.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "-h" | "--help" => {
                println!("{HELP}");
                return Ok(None);
            }
            "--version" => {
                println!("abstractgateway-console {}", env!("CARGO_PKG_VERSION"));
                return Ok(None);
            }
            // `--gateway-url` is the one flag name every app and TUI shares;
            // `--url` stays as its alias.
            "--gateway-url" | "--url" => {
                url = it
                    .next()
                    .cloned()
                    .ok_or_else(|| format!("{a} needs a value"))?
            }
            "--token" => {
                token = it.next().cloned().ok_or("--token needs a value")?;
                token_flag = true;
            }
            "--token-file" => {
                token_file = Some(it.next().cloned().ok_or("--token-file needs a path")?)
            }
            "--wizard" => wizard = Some(true),
            "--browse" => wizard = Some(false),
            "--about" => about = true,
            "--theme" => theme = Some(it.next().cloned().ok_or("--theme needs a value")?),
            other => return Err(format!("unknown argument: {other} (see --help)")),
        }
    }
    if let Some(path) = &token_file {
        if token_flag {
            return Err("give --token or --token-file, not both".into());
        }
        token = read_token_file(path)?;
    }
    Ok(Some(Args {
        url,
        token,
        token_file,
        wizard,
        theme,
        about,
    }))
}

/// `--token-file PATH`: the token is the file's content, surrounding
/// whitespace trimmed (a trailing newline is how every editor and
/// `echo` write it). Unreadable or empty fails LOUDLY at launch — a
/// silent tokenless connect would surface later as a confusing 401.
fn read_token_file(path: &str) -> Result<String, String> {
    let raw = std::fs::read_to_string(path)
        .map_err(|e| format!("--token-file {path}: cannot read it ({e})"))?;
    let token = raw.trim();
    if token.is_empty() {
        return Err(format!("--token-file {path}: the file is empty"));
    }
    Ok(token.to_string())
}

/// The `--about` text: the shared About card (ui-kit `AfAbout`) — this
/// console's name and version, the AbstractFramework and AbstractGateway
/// versions from the `GET /about` read (or why one is missing), the links,
/// the licence line. No package list (operator, round 5).
pub fn about_text(gateway: Result<serde_json::Value, String>) -> String {
    let facts = match &gateway {
        Ok(v) => identity::about_version_facts(Some(v), None),
        Err(e) => identity::about_version_facts(None, Some(e)),
    };
    identity::about_lines(&identity::about_card_rows(&identity::this_app(), &facts)).join("\n")
}

/// CLI entry — returns the process exit code.
pub fn run_cli(argv: &[String]) -> i32 {
    let args = match parse_args(argv) {
        Ok(Some(a)) => a,
        Ok(None) => return 0,
        Err(e) => {
            eprintln!("abstractgateway-console: {e}");
            return 2;
        }
    };

    // Where is the gateway (pointer.rs): flag > env > pointer > default.
    let resolved = pointer::resolve_now(&args.url);

    if args.about {
        // Works without a terminal and without a token (the route is public).
        if let Some(w) = &resolved.warning {
            eprintln!("abstractgateway-console: {w}");
        }
        let url = ui::normalize_url(&resolved.url);
        let read = api::GatewayClient::new(&url, None)
            .about()
            .map_err(|e| e.to_string());
        println!("{}", about_text(read));
        return 0;
    }

    // Headless guard (CI / piped runs): skip cleanly, exit 0.
    if !abstracttui::term::have_tty() {
        println!("abstractgateway-console: needs an interactive terminal — skipping cleanly");
        return 0;
    }

    // R15 §5: the console's own light/dark pair (the web palettes); the
    // default is gateway-dark; --theme picks any abstracttui id.
    // Configuration travels as a parameter — no env var reads here
    // (operator rule; the engine dropped ABSTRACTTUI_THEME in 0.12).
    for w in crate::ui::w::theme::register() {
        eprintln!("abstractgateway-console: theme {w}");
    }
    let picked = args
        .theme
        .clone()
        .unwrap_or_else(|| crate::ui::w::theme::DARK.to_string());
    set_theme_by_id(&picked);

    // Headless / SSH: never run a URL opener (the link is shown instead).
    // AbstractCore's console owns the rule (one rule for both consoles).
    let no_display = abstractcore_console::display_available().err();

    let env_token_set = std::env::var("ABSTRACTGATEWAY_AUTH_TOKEN")
        .map(|t| !t.trim().is_empty())
        .unwrap_or(false);

    let mut app = App::new(Size::new(110, 32));
    let overlays = app.overlays();
    let quitter = app.quitter();
    let actions = app.actions();
    let (tx, rx) = mpsc::channel::<worker::Cmd>();

    let url0 = resolved.url.clone();
    let url_source = resolved.source;
    let pointer_warning = resolved.warning.clone();
    let token0 = args.token.clone();
    let wizard0 = args.wizard;

    let store_slot: Rc<RefCell<Option<Store>>> = Rc::new(RefCell::new(None));
    let store_out = store_slot.clone();
    let ui_slot: Rc<RefCell<Option<UiState>>> = Rc::new(RefCell::new(None));
    let ui_out = ui_slot.clone();

    // The Models/Engines screens' transport reads the client the worker
    // verified (published into this slot on every successful probe).
    let client_slot = transport_http::client_slot();
    let screens_transport: std::sync::Arc<dyn abstractcore_console::ConsoleTransport> =
        std::sync::Arc::new(transport_http::HttpTransport::new(
            client_slot.clone(),
            ui::normalize_url(&url0),
        ));
    let overlays_screens = overlays.clone();

    let tx_mount = tx.clone();
    if let Err(e) = app.mount(move |cx| {
        let store = Store::create(cx);
        *store_out.borrow_mut() = Some(store);
        let ui_state = UiState::create(cx, url0.clone(), token0.clone());
        // Until the first-run read lands, a boot without a flag starts in
        // the guide's Connection step (the terminal must sign in first).
        ui_state.wizard.set(wizard0.unwrap_or(true));
        ui_state.mode_forced.set(wizard0.is_some());
        ui_state.url_source.set(url_source);
        ui_state.pointer_home.set(pointer::home_dir());
        if let Some(w) = pointer_warning.clone() {
            // A bad pointer file: said once, visibly.
            ui_state.pointer_notice.set(Some(w.clone()));
            store.notice.set(Some(w));
        }
        *ui_out.borrow_mut() = Some(ui_state);
        let prober: ui::ProberSlot = Rc::new(RefCell::new(None));
        // Production prober: ONE short-lived thread per verification,
        // FRESH client from the same credential resolution the Probe
        // button uses — never through the worker queue (must not wait
        // behind a 300s test), never sharing the worker's client. The
        // settle posts back through the wake handle; health::settle
        // discards stale generations.
        {
            let wake_probe = abstracttui::reactive::wake_handle();
            let tx_probe = tx_mount.clone();
            *prober.borrow_mut() = Some(Box::new(
                move |url: String, token: Option<String>, gen: u64| {
                    let wake = wake_probe.clone();
                    let tx = tx_probe.clone();
                    std::thread::spawn(move || {
                        let client = crate::api::GatewayClient::new(&url, token.as_deref());
                        let outcome = client.ping().map(|_| ());
                        wake.post(move || crate::health::settle(store, &tx, gen, outcome));
                    });
                },
            ));
        }
        // ONE ScreensCtx, created in the mount scope, sharing this app's
        // notice signal (its toast effect + footer already render it).
        // Who may change the gateway host from Models/Engines (the web's
        // rule: admins only), kept current from the connection.
        let access = ui::screens_access_signal(cx, store);
        let screens = abstractcore_console::screens::ScreensCtx::new(
            cx,
            screens_transport.clone(),
            overlays_screens.clone(),
            access,
            abstractcore_console::screens::ScreensOptions {
                notice: Some(store.notice),
                ..abstractcore_console::screens::ScreensOptions::default()
            },
        );
        let ctx = Ctx {
            tx: tx_mount.clone(),
            overlays: overlays.clone(),
            quitter: quitter.clone(),
            store,
            ui: ui_state,
            modal: Rc::new(RefCell::new(None)),
            entity_drawer: Rc::new(RefCell::new(None)),
            env_token_set,
            no_display: no_display.clone(),
            prober,
            screens,
            screens_transport: screens_transport.clone(),
        };
        // Ctrl+K: the command palette over the engine's Actions registry
        // (the same handlers the root shortcuts call).
        ui::palette::install(cx, &ctx, &actions);
        ui::root(cx, ctx)
    }) {
        eprintln!("abstractgateway-console: mount failed: {e}");
        return 1;
    }

    // Worker thread: owns the HTTP client; posts results to the UI thread.
    let wake = abstracttui::reactive::wake_handle();
    let store = store_slot.borrow().expect("store created");
    let ui_state = ui_slot.borrow().expect("ui state created");
    let token_sink = {
        let wake = wake.clone();
        move |user: String, token: String| {
            let ui = ui_state;
            wake.post(move || {
                ui.token_queue
                    .update(|q| q.push((user.clone(), token.clone())))
            });
        }
    };
    let done_sink = {
        let wake = wake.clone();
        move |form_id: u64, outcome: Result<String, String>| {
            let ui = ui_state;
            wake.post(move || ui.write_done.set(Some((form_id, outcome.clone()))));
        }
    };
    let worker_handle = worker::spawn_with_client_slot(
        store,
        wake,
        rx,
        tx.clone(),
        client_slot,
        token_sink,
        done_sink,
    );

    // Auto-probe at boot ALWAYS (P2-B, cycle-1 UX) — even tokenless: a
    // local dev gateway with open reads is then a ZERO-keystroke
    // connect, and an auth gateway shows its 401 panel immediately
    // (whose copy already teaches the fix) instead of a neutral "not
    // connected" the operator must act on blindly. Through the SAME
    // normalization + token-source bookkeeping the Probe button uses
    // (they must never disagree); a tokenless boot sends the honest
    // "none — no Authorization header sent" source.
    {
        let url = ui::normalize_url(&ui_state.conn_url.get_untracked());
        ui_state.conn_url.set(url.clone());
        let (token, source) = if let Some(path) = &args.token_file {
            (
                args.token.clone(),
                format!("--token-file {path} ({} chars)", args.token.chars().count()),
            )
        } else if !args.token.is_empty() {
            (
                args.token.clone(),
                format!("--token flag ({} chars)", args.token.chars().count()),
            )
        } else if env_token_set {
            let t = std::env::var("ABSTRACTGATEWAY_AUTH_TOKEN")
                .unwrap_or_default()
                .trim()
                .to_string();
            let d = format!(
                "env ABSTRACTGATEWAY_AUTH_TOKEN ({} chars)",
                t.chars().count()
            );
            (t, d)
        } else {
            (String::new(), ui::connection::NO_TOKEN_SENT.to_string())
        };
        ui_state.token_source.set(Some(source));
        let _ = tx.send(worker::Cmd::Connect {
            url,
            token: token.into(),
        });
    }

    // hover_ink arms mode 1003 (motion with no button held) so the 50-odd
    // Buttons across the six screens actually light under the pointer —
    // their hover visuals exist in the engine but never fire without it.
    // Table has no hover state, so the inventory tables stay inert.
    // platform_clipboard stays default-true: this is the interactive
    // binary, and the token copy wants the host clipboard when the
    // terminal does not advertise OSC 52.
    let result = app.run_with(RunConfig {
        hover_ink: true,
        ..RunConfig::default()
    });
    // Drop the sender so an idle worker unblocks and ends. Deliberately
    // NO join: a worker mid-HTTP (slow agent reads up to 300s) would
    // hang quit with the terminal already restored — process exit reaps
    // the thread, and every call is client-side idempotent-safe to
    // abandon (reads, or writes the gateway completes server-side).
    drop(tx);
    drop(worker_handle);

    match result {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("abstractgateway-console: {e}");
            1
        }
    }
}

#[cfg(test)]
mod token_file_args {
    use super::parse_args;

    fn args(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    /// A token file inside the crate's own target dir (tests write nowhere
    /// else); its directory is removed when the returned guard drops.
    struct Scratch(std::path::PathBuf, String);

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn scratch(name: &str, content: &str) -> Scratch {
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("target")
            .join("test-scratch")
            .join(format!("token-file-{}-{name}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("bootstrap-admin-token");
        std::fs::write(&p, content).unwrap();
        let path = p.to_string_lossy().into_owned();
        Scratch(dir, path)
    }

    #[test]
    fn token_file_reads_and_trims_the_token() {
        let guard = scratch("ok", "  s3cret-token\n");
        let p = guard.1.clone();
        let a = parse_args(&args(&["--token-file", &p])).unwrap().unwrap();
        assert_eq!(a.token, "s3cret-token");
        assert_eq!(a.token_file.as_deref(), Some(p.as_str()));
    }

    #[test]
    fn token_file_fails_loudly_when_missing_or_empty() {
        let e = parse_args(&args(&["--token-file", "/nonexistent/agc/token"]))
            .err()
            .expect("missing file is an error");
        assert!(
            e.contains("/nonexistent/agc/token") && e.contains("cannot read"),
            "{e}"
        );
        let guard = scratch("empty", " \n");
        let p = guard.1.clone();
        let e = parse_args(&args(&["--token-file", &p]))
            .err()
            .expect("empty is an error");
        assert!(e.contains("empty"), "{e}");
        assert!(
            parse_args(&args(&["--token-file"])).is_err(),
            "needs a path"
        );
    }

    #[test]
    fn token_and_token_file_are_exclusive() {
        let guard = scratch("both", "t");
        let p = guard.1.clone();
        let e = parse_args(&args(&["--token", "x", "--token-file", &p]))
            .err()
            .expect("both flags refused");
        assert!(e.contains("not both"), "{e}");
    }

    #[test]
    fn help_gives_the_token_directly_and_names_where_it_comes_from() {
        assert!(super::HELP.contains("[--gateway-url URL] [--token <token>]"));
        assert!(super::HELP.contains("the admin token `abstractgateway serve`"));
        // Operator rule (wave 2): the token is a direct parameter; the
        // help never steers to an env var or a token file.
        assert!(!super::HELP.contains("prefer"), "{}", super::HELP);
        assert!(!super::HELP.contains("ABSTRACTGATEWAY_AUTH_TOKEN"));
        assert!(!super::HELP.contains("bootstrap-admin-token"));
        assert!(!super::HELP.contains("--token-file"), "{}", super::HELP);
    }

    #[test]
    fn gateway_url_is_the_flag_and_url_its_alias() {
        let a = parse_args(&args(&["--gateway-url", "http://h:1"]))
            .unwrap()
            .unwrap();
        assert_eq!(a.url, "http://h:1");
        let a = parse_args(&args(&["--url", "http://h:2"]))
            .unwrap()
            .unwrap();
        assert_eq!(a.url, "http://h:2");
        let e = parse_args(&args(&["--gateway-url"]))
            .err()
            .expect("needs a value");
        assert!(e.contains("--gateway-url needs a value"), "{e}");
        assert!(super::HELP.contains("--url is an alias"));
    }
}

#[cfg(test)]
mod first_run_args {
    use super::parse_args;

    fn args(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn no_mode_flag_defers_to_the_first_run_state() {
        let a = parse_args(&args(&[])).unwrap().unwrap();
        assert_eq!(
            a.wizard, None,
            "neither flag: the gateway's first run decides"
        );
        let a = parse_args(&args(&["--browse"])).unwrap().unwrap();
        assert_eq!(a.wizard, Some(false));
        let a = parse_args(&args(&["--wizard"])).unwrap().unwrap();
        assert_eq!(a.wizard, Some(true));
    }
}

#[cfg(test)]
mod help_screen_keys_tests {
    use super::HELP;
    use crate::ui::{screen_key, NAV_ORDER, SCREENS};

    /// `--help` names every navigable screen with the shell's real key
    /// ("<k> <Screen>"), from the table — never a stale number.
    #[test]
    fn help_names_every_screen_with_its_real_key() {
        let flat = HELP.split_whitespace().collect::<Vec<_>>().join(" ");
        for &i in NAV_ORDER.iter() {
            let label = SCREENS[i];
            let key = screen_key(i).unwrap_or_else(|| panic!("{label} has no key"));
            assert!(
                flat.contains(&format!("{key} {label}")),
                "--help lacks `{key} {label}`"
            );
        }
        assert!(
            flat.contains("1-9, 0, V H T N S I screens"),
            "the KEYS line"
        );
    }
}
