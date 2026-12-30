//! EYEBALL AIDS (ignored by default): print the real rendered screens of
//! the 0.13 surfaces — the command palette and the Accounts row menu — so
//! a human eye can judge the layout. Run with:
//! `cargo test --test zz_eyeball -- --ignored --nocapture`

#[path = "accounts_fixture/mod.rs"]
mod accounts_fixture;
mod r8w4;

use abstractgateway_console::store::accounts::accounts_from_payload;
use abstractgateway_console::store::{entities_from_payload, users_from_payload, Loadable};
use abstractgateway_console::ui::{self, users};
use r8w4::{harness, Mount};
use serde_json::json;

#[test]
#[ignore = "prints screens for human inspection (--ignored --nocapture)"]
fn eyeball_palette() {
    let mut h = harness((130, 40), Mount::Root);
    h.ui.wizard.set(false);
    let s = h.key(&[0x0b]);
    println!("=== PALETTE OPEN ===\n{s}");
    h.type_text("mod");
    let s = h.turns(2);
    println!("=== PALETTE FILTERED 'mod' ===\n{s}");
}

#[test]
#[ignore = "prints screens for human inspection (--ignored --nocapture)"]
fn eyeball_context_menu() {
    let mut h = harness((120, 40), Mount::Page(page_view));
    h.admin();
    let mut alice =
        accounts_fixture::user_row("alice", false, "alice@example.test", "", true, false);
    alice["openai_api"] = json!(true);
    alice["actions"]["openai_api"] = json!({"available": true, "reason": null});
    h.store.accounts.set(Loadable::Ready(
        accounts_from_payload(&json!({"accounts": [alice]})).unwrap(),
    ));
    h.store
        .users
        .set(Loadable::Ready(users_from_payload(&json!({"users": [
            {"user_id": "alice", "tenant_id": "default", "roles": ["user"], "enabled": true}
        ]}))));
    h.store.entities.set(Loadable::Ready(entities_from_payload(
        &json!({"entities": []}),
    )));
    h.turns(3);
    let screen = h.turns(1);
    let (row, col) = screen
        .lines()
        .enumerate()
        .find_map(|(i, l)| l.find("alice").map(|c| (i, l[..c].chars().count())))
        .unwrap();
    let click = format!("\x1b[<2;{x};{y}M\x1b[<2;{x};{y}m", x = col + 2, y = row + 1);
    let s = h.key(click.as_bytes());
    println!("=== CONTEXT MENU OPEN ===\n{s}");
}

fn page_view(ctx: &ui::Ctx, cx: abstracttui::prelude::Scope) -> abstracttui::prelude::View {
    let t = abstracttui::prelude::use_theme(cx).get().tokens;
    users::view(cx, ctx, &t)
}
