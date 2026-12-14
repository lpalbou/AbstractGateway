// Browser checks of the console Sandbox on the kit chat island (DESIGN-v3 §8,
// round 3), run by tests/test_gateway_console_browser_sandbox.py against a
// hermetic scratch gateway whose input.text route points at a fake
// OpenAI-compatible server (no model anywhere).
//
//   node sandbox_chat.mjs <base-url> <admin-token> <playwright-node-modules>
//
// Prints one JSON line: {"failures": [...], "checks": N, "sandboxRequests": N}.
import { createRequire } from "node:module";
import path from "node:path";
import { mkdirSync } from "node:fs";

const [BASE, ADMIN, PW] = process.argv.slice(2);
const require = createRequire(path.join(PW, "/"));
const { chromium } = require("playwright-core");

const failures = [];
let checks = 0;
function check(ok, what, detail) {
  checks += 1;
  if (!ok) failures.push(detail === undefined ? what : `${what}: ${JSON.stringify(detail)}`);
}

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined });
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => failures.push(`pageerror: ${e.message}`));
  // Never probe the machine's local engines: the only provider is the fake endpoint.
  await page.route(/\/api\/gateway\/discovery\/providers(\?.*)?$/, (r) => r.fulfill({ json: { items: [{ name: "endpoint:fake", display_name: "Fake", available: true }] } }));
  await page.route(/\/api\/gateway\/engines(\/jobs)?(\?.*)?$/, (r) => r.fulfill({ status: 503, json: { detail: "browser test: engines are not probed" } }));
  await page.route(/\/api\/gateway\/host\/state(\?.*)?$/, (r) => r.fulfill({ status: 503, json: { detail: "browser test: host is not probed" } }));
  let sandboxRequests = 0;
  page.on("request", (req) => { if (req.method() === "POST" && req.url().endsWith("/api/gateway/sandbox/generate")) sandboxRequests += 1; });

  // This suite verifies chat widgets, independently of the first-run sign-in UI.
  const login = await page.request.post(`${BASE}/api/gateway/session/login`, {
    headers: { Origin: BASE }, data: { user_id: "admin", token: ADMIN },
  });
  if (!login.ok()) throw new Error(`fixture sign-in failed: HTTP ${login.status()}`);
  await page.goto(`${BASE}/console`);
  await page.waitForFunction(() => document.body.classList.contains("signed-in"), null, { timeout: 30000 });
  await page.evaluate(() => document.getElementById("tab-button-sandbox").click());
  await page.waitForTimeout(800);

  // 1. The island is mounted (the kit's panel-chat thread + composer).
  const root = page.locator("#sandbox-chat-root");
  check(await root.locator(".af-sandbox-chat.pc-workflow-chat").count() === 1, "the kit Sandbox chat island is mounted in #sandbox-chat-root");
  check(await root.locator(".pc-chat-thread").count() === 1, "panel-chat thread present");
  const textarea = root.locator("textarea.pc-composer__textarea");
  check(await textarea.count() === 1, "panel-chat composer textarea present");
  check(await root.getByRole("button", { name: "Attach file" }).count() === 1, "standard Attach control present");
  check(await page.locator("#sandbox-prompt, #sandbox-run, #sandbox-transcript").count() === 0, "the console's own composer is gone");
  check(await root.locator(".pc-composer--compact").count() === 1, "Sandbox uses the rounded shared composer by default");
  check(await textarea.getAttribute("rows") === "2", "the default composer starts with multiple text lines");
  check(await root.locator(".pc-composer__send--compact svg").count() === 1, "the shared send button has its accessible icon");
  const draft = "Compare these options\nKeep the accessible choice\nExplain the difference";
  await textarea.fill(draft);
  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await textarea.scrollIntoViewIfNeeded();
    const composer = root.locator(".pc-composer");
    const geometry = await composer.evaluate((element) => {
      const box = element.getBoundingClientRect();
      const field = element.querySelector("textarea");
      const send = element.querySelector(".pc-composer__send--compact");
      return { width: box.width, left: box.left, right: box.right, viewport: innerWidth,
        radius: parseFloat(getComputedStyle(element).borderRadius), lines: field.value.split("\n").length,
        sendRadius: send ? parseFloat(getComputedStyle(send).borderRadius) : null, sendWidth: send ? send.getBoundingClientRect().width : 0 };
    });
    check(geometry.left >= -1 && geometry.right <= geometry.viewport + 1, `composer fits at ${viewport.width}px`, geometry);
    check(geometry.radius >= 24 && geometry.sendRadius >= geometry.sendWidth / 2 - 1, `rounded input and circular send survive console styles at ${viewport.width}px`, geometry);
    check((await textarea.inputValue()) === draft && geometry.lines === 3, `multiline draft survives resize at ${viewport.width}px`);
    if (process.env.ABSTRACTGATEWAY_COMPOSER_SHOTS) {
      mkdirSync(process.env.ABSTRACTGATEWAY_COMPOSER_SHOTS, { recursive: true });
      await composer.screenshot({ path: path.join(process.env.ABSTRACTGATEWAY_COMPOSER_SHOTS, `console-composer-${viewport.width}.png`) });
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  // 2. Every output mode the console offers is still a button around the island.
  const modes = await page.evaluate(() => ({
    expected: sandboxCandidateRows().map((row) => sandboxRouteShortLabel(row)),
    buttons: [...document.querySelectorAll("#sandbox-output-modes .sandbox-mode")].map((b) => ({ label: b.querySelector(".sandbox-mode-main")?.textContent || "", disabled: b.disabled, unconfigured: b.classList.contains("is-unconfigured") })),
  }));
  check(modes.expected.length >= 2 && modes.expected[0] === "Text", "the sandbox offers Text plus the configured media modes", modes.expected);
  check(JSON.stringify(modes.buttons.map((b) => b.label)) === JSON.stringify(modes.expected), "one mode button per output mode, in order", modes);
  check(modes.buttons.every((b) => !b.disabled), "no mode button is greyed out", modes.buttons);
  for (const id of ["sandbox-system", "sandbox-reasoning", "sandbox-speculation"]) check(await page.locator(`#${id}`).isVisible(), `text mode keeps #${id}`);

  // 3. A text send goes through POST /sandbox/generate and the reply renders in the thread.
  if (await textarea.count() !== 1) {
    console.log(JSON.stringify({ failures, checks, sandboxRequests }));
    process.exit(0);
  }
  await textarea.fill("Say hello from the browser test");
  await textarea.press("Enter");
  await page.waitForFunction(() => /Fake reply/.test(document.getElementById("sandbox-chat-root").textContent || ""), null, { timeout: 60000 }).catch(() => {});
  check(sandboxRequests === 1, "the text send posted /api/gateway/sandbox/generate once", sandboxRequests);
  const thread = await root.locator(".pc-chat-thread").innerText();
  check(/Say hello from the browser test/.test(thread), "the user's message is in the thread", thread.slice(0, 400));
  check(/Fake reply/.test(thread) && /Say hello from the browser test/.test(thread), "the fake model's reply is in the thread", thread.slice(0, 400));
  check(await root.locator(".pc-chat-item--assistant .pc-chat-body strong").count() >= 1, "the reply's markdown is rendered by the kit card");
  check((await textarea.inputValue()) === "", "the draft is cleared after the send");

  // 3b. A send that fails is the kit's "Not sent" message (the reason, Retry / Edit / Delete), not a
  // console error line; Retry sends the same words once and the reply replaces it.
  const shots = process.env.ABSTRACTGATEWAY_SANDBOX_SHOTS;
  if (shots) mkdirSync(shots, { recursive: true });
  let generate = "fail";
  await page.route(/\/api\/gateway\/sandbox\/generate$/, (r) => {
    if (generate === "fail") return r.fulfill({ status: 502, json: { detail: "browser test: the model did not answer" } });
    if (generate === "long") return r.fulfill({ json: { ok: true, response: Array.from({ length: 80 }, (_, i) => `Line ${i + 1} of a long answer that makes the thread scroll.`).join("\n\n") } });
    return r.continue();
  });
  const words = "Answer me after one failure";
  await textarea.fill(words);
  await textarea.press("Enter");
  const unsent = root.locator(".pc-chat-item--unsent");
  await unsent.waitFor({ timeout: 30000 }).catch(() => {});
  check(await unsent.count() === 1, "a failed send stays in the thread as one Not sent message");
  const unsentText = await unsent.innerText().catch(() => "");
  check(/Not sent/.test(unsentText) && /the model did not answer/.test(unsentText) && unsentText.includes(words), "the Not sent message shows the words and the gateway's reason", unsentText);
  check(await unsent.locator('[data-action="retry-send"]').count() === 1 && await unsent.locator('[data-action="edit-unsent"]').count() === 1 && await unsent.locator('[data-action="discard-unsent"]').count() === 1, "Not sent offers Retry, Edit and Delete");
  check(await root.locator(".pc-chat-item--error, .pc-workflow-chat__error").count() === 0, "no console error message or banner beside it");
  check(await root.locator(".pc-chat-item--user").filter({ hasText: words }).count() === 1, "the words are in the thread once");
  check((await textarea.inputValue()) === "", "the message box is empty after the failed send");
  if (shots) await root.screenshot({ path: path.join(shots, "sandbox-not-sent.png") });
  generate = "pass";
  const before = sandboxRequests;
  await unsent.locator('[data-action="retry-send"]').click();
  await page.waitForFunction((w) => (document.getElementById("sandbox-chat-root").textContent || "").includes(`Fake reply to: ${w}`), words, { timeout: 60000 }).catch(() => {});
  check(sandboxRequests === before + 1, "Retry posted the send once", sandboxRequests - before);
  check(await unsent.count() === 0, "the Not sent message is gone once Retry went");
  check(await root.locator(".pc-chat-item--user").filter({ hasText: words }).count() === 1, "after Retry the words are in the thread once");
  check((await root.locator(".pc-chat-thread").innerText()).includes(`Fake reply to: ${words}`), "Retry's reply is in the thread");

  // 3b'. A failed send WITH files is not "Not sent" (Retry would resend the words only): the words and the
  // file go back in the box, the reason shows under the chat, and Send sends both again.
  await page.locator("#sandbox-file-input").setInputFiles({ name: "note.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await root.locator(".af-sandbox-chat__chip.is-attached").waitFor({ timeout: 30000 }).catch(() => {});
  generate = "fail";
  const withFile = "Read the attached note";
  await textarea.fill(withFile);
  await textarea.press("Enter");
  await page.waitForFunction(() => /^Not sent: /.test(document.getElementById("sandbox-message").textContent || ""), null, { timeout: 30000 }).catch(() => {});
  check((await page.locator("#sandbox-message").innerText()).includes("the model did not answer") && /back in the box/.test(await page.locator("#sandbox-message").innerText()), "a failed send with files says why under the chat", await page.locator("#sandbox-message").innerText());
  check((await textarea.inputValue()) === withFile, "its words are back in the message box", await textarea.inputValue());
  check(await root.locator(".af-sandbox-chat__chip.is-attached").filter({ hasText: "note.txt" }).count() === 1, "its file is back in the composer");
  check(await root.locator(".pc-chat-item--unsent").count() === 0 && await root.locator(".pc-chat-item--user").filter({ hasText: withFile }).count() === 0, "no Not sent copy and no attempt left in the thread");
  if (shots) await root.locator("xpath=..").screenshot({ path: path.join(shots, "sandbox-not-sent-files.png") });
  await textarea.press("End");
  await textarea.type(" ");
  check((await page.locator("#sandbox-message").innerText()) === "", "an edit clears the send problem line");
  generate = "pass";
  await textarea.press("Enter");
  await page.waitForFunction((w) => (document.getElementById("sandbox-chat-root").textContent || "").includes(`Fake reply to: ${w}`), withFile, { timeout: 60000 }).catch(() => {});
  check((await root.locator(".pc-chat-thread").innerText()).includes(`Fake reply to: ${withFile}`), "Send again goes with the same words");
  check(await root.locator(".af-sandbox-chat__chip").count() === 0, "and its file left the composer with it");

  // 3c. Jump buttons: shown after the person scrolls a long thread, in a gutter that covers no text.
  generate = "long";
  await textarea.fill("Give me a long answer");
  await textarea.press("Enter");
  await page.waitForFunction(() => /Line 80 of a long answer/.test(document.getElementById("sandbox-chat-root").textContent || ""), null, { timeout: 30000 }).catch(() => {});
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.waitForTimeout(300);
    const scroller = root.locator(".pc-chat-thread");
    await scroller.hover();
    await page.mouse.wheel(0, -1500);
    await page.waitForTimeout(300);
    const jump = await root.evaluate((el) => {
      const rect = (n) => { const b = n.getBoundingClientRect ? n.getBoundingClientRect() : n; return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
      const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      const thread = el.querySelector(".pc-chat-thread");
      const box = el.querySelector(".pc-chat-jump");
      const view = rect(thread);
      const buttons = [...el.querySelectorAll(".pc-chat-jump__button")].filter((b) => !b.hidden && b.getBoundingClientRect().width > 0);
      // Every visible line box of message text (not a bubble's padding; clipped by the thread).
      const texts = [];
      for (const body of el.querySelectorAll(".pc-chat-item .pc-chat-body")) {
        const range = document.createRange();
        range.selectNodeContents(body);
        for (const r of range.getClientRects()) if (r.width > 0 && r.height > 0 && hit(rect(r), view)) texts.push(rect(r));
      }
      // A wide thread has a gutter: nothing may overlap. A narrow one has a band at its bottom edge,
      // opaque while it shows: text scrolls under it (hidden, never drawn through the buttons).
      const band = getComputedStyle(box).width !== "0px";
      const under = getComputedStyle(box, "::before");
      const opaque = band && under.opacity === "1" && !/rgba\(.*,\s*0\)$|transparent/.test(under.backgroundColor);
      const covered = band && opaque ? [] : buttons.flatMap((b) => texts.filter((t) => hit(rect(b), t)).map((t) => ({ button: b.getAttribute("data-action"), text: t })));
      return { shown: box.getAttribute("data-visible") === "true", band, opaque, buttons: buttons.map((b) => b.getAttribute("data-action")), covered: covered.slice(0, 3) };
    });
    check(jump.shown && jump.buttons.length >= 1, `jump buttons show after a scroll at ${viewport.width}px`, jump);
    check(jump.band === (viewport.width < 480), `jump buttons in a gutter on a wide thread, a band on a narrow one, at ${viewport.width}px`, jump);
    check(jump.covered.length === 0, `jump buttons cover no message text at ${viewport.width}px`, jump);
    if (shots) await page.screenshot({ path: path.join(shots, `sandbox-jump-${viewport.width}.png`) });
    await page.waitForTimeout(1900);
    check(await root.locator('.pc-chat-jump[data-visible="true"]').count() === 0, `jump buttons hide again after the scroll at ${viewport.width}px`);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.unroute(/\/api\/gateway\/sandbox\/generate$/);

  // 4. An unconfigured mode stays choosable and says why it cannot send.
  const unconfigured = modes.buttons.findIndex((b) => b.unconfigured);
  check(unconfigured >= 0, "the fixture has at least one unconfigured mode (so the blocked notice is exercised)", modes.buttons);
  if (unconfigured >= 0) {
    await page.locator("#sandbox-output-modes .sandbox-mode").nth(unconfigured).click();
    const notice = await root.locator(".pc-workflow-chat__blocked").innerText().catch(() => "");
    check(/is not configured yet/.test(notice), "an unconfigured mode shows the blocked notice", notice);
    check(await textarea.isDisabled(), "the composer is disabled while the mode cannot send");
    check(!(await page.locator("#sandbox-system").isVisible()), "media modes hide the text-only settings");
    await page.locator("#sandbox-output-modes .sandbox-mode").first().click();
  }

  // 5. Clear empties the thread.
  await root.getByRole("button", { name: "Clear chat" }).click();
  check(await root.locator(".pc-chat-item").count() === 0, "Clear empties the thread");
  // The console's Docs drawer is a second island over the same default composer.
  await page.getByRole("button", { name: "Docs assistant", exact: true }).click();
  const docs = page.locator(".pc-docs-assistant");
  await docs.waitFor({ state: "visible" });
  check(await docs.locator(".pc-composer--compact").count() === 1, "Docs assistant uses the rounded shared default too");
  check(await docs.locator("textarea").getAttribute("rows") === "2", "Docs assistant does not pin the old single-line layout");
  // The Docs assistant's send can morph into Stop: its icons are send, stop and loader.
  check(await docs.locator('.pc-composer__send--compact[aria-label="Send"] svg').count() >= 1, "Docs assistant retains the shared accessible send icon");
  console.log(JSON.stringify({ failures, checks, sandboxRequests }));
} finally {
  await browser.close();
}
