//! Engine 0.8+ closes a Modal on a press OUTSIDE its panel — through the
//! engine's default path, which knows nothing of the console's dirty
//! guard or its modal bookkeeping. `ui::open_form_guarded` routes the
//! outside press through the SAME guard and closer the Esc key uses
//! (overlays.on_outside_press replaces the default rule). Delete that
//! routing and `guarded_form_survives_an_outside_press` goes RED: the
//! engine would close the form without asking.

mod r8w4;

use std::cell::Cell;

use abstractgateway_console::ui::{self, w};
use abstracttui::prelude::*;
use r8w4::{harness, Mount};

thread_local! {
    /// How many times the outside press / Esc consulted the form's guard.
    static GUARD_CALLS: Cell<u32> = const { Cell::new(0) };
    /// What the guard answers: true = BLOCK the close (a dirty form).
    static BLOCK: Cell<bool> = const { Cell::new(false) };
}

const SENTINEL: &str = "FORM BODY SENTINEL";

fn page(ctx: &ui::Ctx, cx: Scope) -> View {
    let c = ctx.clone();
    let t = use_theme(cx).get_untracked().tokens;
    Element::new()
        .style(LayoutStyle::column().grow(1.0))
        .child(
            Element::new()
                .style(LayoutStyle::row().h(1).shrink(0.0))
                .child(
                    Button::new("Open form")
                        .on_click(move || {
                            w::FormModal::new("Outside-press form").size(50, 12).open(
                                &c,
                                cx,
                                |_mcx, _close, guard, _w| {
                                    *guard.borrow_mut() = Some(Box::new(|| {
                                        GUARD_CALLS.with(|g| g.set(g.get() + 1));
                                        BLOCK.with(|b| b.get())
                                    }));
                                    text(SENTINEL)
                                },
                            );
                        })
                        .element(cx, &t)
                        .build(),
                )
                .build(),
        )
        .build()
}

/// A press at the screen's top-left corner: on the 0.9 backdrop, outside
/// the centred 50x12 panel.
fn click_outside(h: &mut r8w4::Harness) -> String {
    h.key(b"\x1b[<0;3;3M\x1b[<0;3;3m")
}

#[test]
fn guarded_form_survives_an_outside_press() {
    BLOCK.with(|b| b.set(true));
    GUARD_CALLS.with(|g| g.set(0));
    let mut h = harness((120, 40), Mount::Page(page));
    let s = h.click_text("Open form");
    assert!(s.contains(SENTINEL), "form did not open:\n{s}");
    let s = click_outside(&mut h);
    assert!(
        s.contains(SENTINEL),
        "a stray outside click closed a DIRTY form (the guard was bypassed):\n{s}"
    );
    assert_eq!(
        GUARD_CALLS.with(|g| g.get()),
        1,
        "the outside press did not consult the form's guard"
    );
}

#[test]
fn clean_form_closes_on_an_outside_press_through_the_console_closer() {
    BLOCK.with(|b| b.set(false));
    GUARD_CALLS.with(|g| g.set(0));
    let mut h = harness((120, 40), Mount::Page(page));
    let s = h.click_text("Open form");
    assert!(s.contains(SENTINEL), "form did not open:\n{s}");
    let s = click_outside(&mut h);
    assert!(
        !s.contains(SENTINEL),
        "a clean form should close on an outside press:\n{s}"
    );
    assert_eq!(
        GUARD_CALLS.with(|g| g.get()),
        1,
        "the close must still go through the guard lane (one consult)"
    );
}
