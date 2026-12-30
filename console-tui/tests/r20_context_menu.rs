//! Right-click on an Accounts row (engine 0.13's ContextMenu through
//! `DataTable::on_context`): the menu carries the SAME actions the row's
//! glyphs carry, and a pick dispatches through the SAME `row_action`
//! lane — a refused pick answers with the reason instead of acting.

#[path = "accounts_fixture/mod.rs"]
mod accounts_fixture;
mod r8w4;

use abstractgateway_console::store::accounts::accounts_from_payload;
use abstractgateway_console::store::{entities_from_payload, users_from_payload, Loadable};
use abstractgateway_console::ui::{self, users};
use r8w4::{harness, Mount};
use serde_json::json;

fn page_view(ctx: &ui::Ctx, cx: abstracttui::prelude::Scope) -> abstracttui::prelude::View {
    let t = abstracttui::prelude::use_theme(cx).get().tokens;
    users::view(cx, ctx, &t)
}

fn page() -> r8w4::Harness {
    let mut h = harness((120, 40), Mount::Page(page_view));
    h.admin();
    let mut alice =
        accounts_fixture::user_row("alice", false, "alice@example.test", "", true, false);
    alice["openai_api"] = json!(true);
    alice["actions"]["openai_api"] = json!({"available": true, "reason": null});
    let payload = json!({"accounts": [alice]});
    h.store
        .accounts
        .set(Loadable::Ready(accounts_from_payload(&payload).unwrap()));
    h.store
        .users
        .set(Loadable::Ready(users_from_payload(&json!({"users": [
            {"user_id": "alice", "tenant_id": "default", "roles": ["user"], "enabled": true}
        ]}))));
    h.store.entities.set(Loadable::Ready(entities_from_payload(
        &json!({"entities": []}),
    )));
    h.turns(3);
    h
}

/// Right-click (SGR button 2) the first occurrence of `text` on screen.
fn right_click_text(h: &mut r8w4::Harness, text: &str) -> String {
    let screen = h.turns(1);
    let (row, col) = screen
        .lines()
        .enumerate()
        .find_map(|(i, l)| l.find(text).map(|c| (i, l[..c].chars().count())))
        .unwrap_or_else(|| panic!("{text:?} not on screen:\n{screen}"));
    let click = format!("\x1b[<2;{x};{y}M\x1b[<2;{x};{y}m", x = col + 2, y = row + 1);
    h.key(click.as_bytes())
}

#[test]
fn right_click_opens_the_row_menu_with_the_row_actions() {
    let mut h = page();
    let s = right_click_text(&mut h, "alice");
    // The menu lists the same verbs the row's glyph buttons carry.
    for verb in ["Email", "Logs", "OpenAI API"] {
        assert!(s.contains(verb), "menu lacks {verb}:\n{s}");
    }
    // The selection followed the right-click (row keys are
    // tenant-qualified).
    assert_eq!(
        h.ui.acc_key.get_untracked().as_deref(),
        Some("default/alice")
    );
}

#[test]
fn a_menu_pick_dispatches_through_the_row_action_lane() {
    let mut h = page();
    right_click_text(&mut h, "alice");
    // Click the menu's "Email" row: the email form opens (the same form
    // the row's @ glyph opens).
    let s = h.click_text("Email");
    assert!(
        s.contains("alice") && (s.contains("Email address") || s.contains("Mailbox")),
        "the Email dialog should open from the menu pick:\n{s}"
    );
}

#[test]
fn escape_dismisses_the_menu_without_acting() {
    let mut h = page();
    let s = right_click_text(&mut h, "alice");
    assert!(s.contains("Logs"), "menu open:\n{s}");
    let s = h.esc();
    assert!(!s.contains("Logs"), "Escape should close the menu:\n{s}");
}
