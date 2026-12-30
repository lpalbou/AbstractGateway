//! The command palette (engine 0.13): Ctrl+K opens the engine's
//! CommandPalette over the Actions registry `ui::palette::install`
//! fills. A verb chosen in the palette runs the SAME handler its key
//! runs — jumps jump in browse mode and REFUSE with the browse-mode
//! sentence in the wizard.

mod r8w4;

use r8w4::{harness, Mount};

use abstractgateway_console::ui::{SCREEN_CONNECTION, SCREEN_PROVIDERS};

const CTRL_K: &[u8] = &[0x0b];

#[test]
fn ctrl_k_opens_the_palette_and_a_typed_jump_switches_screens() {
    let mut h = harness((130, 40), Mount::Root);
    h.ui.wizard.set(false);
    assert_eq!(h.ui.screen.get_untracked(), SCREEN_CONNECTION);
    let s = h.key(CTRL_K);
    assert!(
        s.contains("Go to Providers"),
        "the palette should list the screen jumps:\n{s}"
    );
    h.type_text("providers");
    let s = h.key(b"\r");
    assert_eq!(
        h.ui.screen.get_untracked(),
        SCREEN_PROVIDERS,
        "Enter on the filtered row should jump:\n{s}"
    );
}

#[test]
fn palette_jump_in_the_wizard_refuses_with_the_reason() {
    let mut h = harness((130, 40), Mount::Root);
    h.ui.wizard.set(true);
    h.key(CTRL_K);
    h.type_text("providers");
    let s = h.key(b"\r");
    assert_eq!(
        h.ui.screen.get_untracked(),
        SCREEN_CONNECTION,
        "a wizard jump must not switch screens:\n{s}"
    );
    let notice = h.store.notice.get_untracked().unwrap_or_default();
    assert!(
        notice.contains("browse mode"),
        "the refusal must say WHY (shared handler with the key): {notice:?}"
    );
}

#[test]
fn escape_closes_the_palette_and_runs_nothing() {
    let mut h = harness((130, 40), Mount::Root);
    h.ui.wizard.set(false);
    let s = h.key(CTRL_K);
    assert!(s.contains("Go to Providers"), "{s}");
    let s = h.esc();
    assert!(
        !s.contains("Go to Providers"),
        "Escape should close the palette:\n{s}"
    );
    assert_eq!(h.ui.screen.get_untracked(), SCREEN_CONNECTION);
}

#[test]
fn the_palette_is_one_click_in_the_status_bar() {
    let mut h = harness((130, 40), Mount::Root);
    h.ui.wizard.set(false);
    let s = h.click_text("⌘");
    assert!(
        s.contains("Go to Providers"),
        "the status bar's ⌘ button should open the palette:\n{s}"
    );
}
