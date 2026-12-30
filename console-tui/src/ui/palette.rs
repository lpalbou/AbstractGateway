//! The command palette (engine 0.13): every console verb one Ctrl+K
//! away, found by typing. The engine's `Actions` registry carries the
//! SAME handlers the root shortcuts call (`jump_to_screen`,
//! `refresh_key`, `quit_key`, the openers), so a verb behaves
//! identically whether it is typed, clicked in the palette, or pressed
//! as a key — the wizard refusals and the running-job quit guard
//! included. Chords are registered for DISPLAY (the palette's
//! right-aligned column): the engine dispatches a registry chord only
//! when nothing in the tree consumed it, and the root shortcuts consume
//! these first, so nothing fires twice.

use abstracttui::app::{Actions, CommandPalette};
use abstracttui::prelude::*;

use super::{about, docs, host, shell, welcome, Ctx};
use super::{jump_to_screen, quit_key, refresh_key, screen_key, w, NAV_ORDER, SCREENS};

/// The palette's own entry (hidden from its list).
pub const OPEN: &str = "Command palette";

thread_local! {
    /// The one opener (set by `install`): the Ctrl+K action and the
    /// status bar's ⌘ button share it — mouse parity for the chord.
    static OPENER: std::cell::RefCell<Option<std::rc::Rc<dyn Fn()>>> =
        const { std::cell::RefCell::new(None) };
}

/// Open the palette now (the ⌘ button's click). A no-op before `install`
/// has run — and it always has: every root mount installs first.
pub fn open_now() {
    let f = OPENER.with(|o| o.borrow().clone());
    if let Some(f) = f {
        f();
    }
}

/// Register every palette verb and the Ctrl+K opener. Called once from
/// the mount scope, after the `Ctx` exists.
pub fn install(cx: Scope, ctx: &Ctx, actions: &Actions) {
    // Screen jumps, in the rail's order, each wearing its real key.
    for &i in NAV_ORDER.iter() {
        let ctx_i = ctx.clone();
        actions.register(
            format!("Go to {}", SCREENS[i]),
            screen_key(i).map(|k| KeyChord::plain(Key::Char(k))),
            move || jump_to_screen(&ctx_i, i),
        );
    }
    let ctx_r = ctx.clone();
    actions.register(
        "Refresh this screen",
        Some(KeyChord::plain(Key::Char('r'))),
        move || refresh_key(&ctx_r),
    );
    actions.register(
        "Switch light / dark theme",
        Some(KeyChord::new(Mods::CTRL, Key::Char('t'))),
        w::theme::flip,
    );
    let ctx_g = ctx.clone();
    actions.register(
        "Setup guide",
        Some(KeyChord::new(Mods::CTRL, Key::Char('g'))),
        move || welcome::guide_key(&ctx_g, cx),
    );
    let ctx_k = ctx.clone();
    actions.register(
        "Keys on this screen",
        Some(KeyChord::plain(Key::Char('?'))),
        move || shell::open_keys(&ctx_k, cx),
    );
    let ctx_a = ctx.clone();
    actions.register("About", Some(KeyChord::plain(Key::F(1))), move || {
        about::open(&ctx_a, cx)
    });
    let ctx_d = ctx.clone();
    actions.register(
        "Docs assistant",
        Some(KeyChord::plain(Key::F(2))),
        move || docs::open(&ctx_d, cx),
    );
    let ctx_h = ctx.clone();
    actions.register(
        "Gateway host (pause, restart, update)",
        Some(KeyChord::plain(host::OPEN_KEY)),
        move || host::open(&ctx_h, cx),
    );
    let ctx_q = ctx.clone();
    actions.register("Quit", Some(KeyChord::plain(Key::Char('q'))), move || {
        quit_key(&ctx_q)
    });

    // The opener LAST, hidden from its own list. A form modal is a
    // decision surface: while one is open (alive — the engine may have
    // closed it without us), the palette stays shut rather than running
    // verbs under it.
    let registry = actions.clone();
    let overlays = ctx.overlays.clone();
    let modal_slot = ctx.modal.clone();
    let opener: std::rc::Rc<dyn Fn()> = std::rc::Rc::new(move || {
        let modal_open = modal_slot
            .borrow()
            .as_ref()
            .map(|m| m.layer().is_alive())
            .unwrap_or(false);
        if modal_open {
            return;
        }
        CommandPalette::new(&registry)
            .overlays(&overlays)
            .hide(OPEN)
            .open(cx);
    });
    OPENER.with(|o| *o.borrow_mut() = Some(opener.clone()));
    actions.register(
        OPEN,
        Some(KeyChord::new(Mods::CTRL, Key::Char('k'))),
        move || opener(),
    );
}
