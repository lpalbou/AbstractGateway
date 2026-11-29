### Changed

- **After a restart, each person's runtime is ready in about half a second instead of one to one and a half**
  (`hosts/bundle_host.py`, `service.py`). Every runtime used to compile every workflow version in the workflow
  folder again, one runtime after the other, and each build ran full garbage collections over everything built
  before it. Now a bundle file is compiled once per gateway process: the first runtime that reads it compiles it,
  and every other runtime compiles a workflow the first time one of its runs or pages needs it (a few
  milliseconds). `serve --gc-tuning on` (the default) now raises the garbage collector's thresholds when the
  gateway starts, not only once it has started. Measured with nine accounts, 26,000 stored runs and 283 workflow
  files: all runtimes built 7 s after the start instead of 13 s, requests answered two to three times faster
  meanwhile, and the gateway keeps 1.5 million objects in memory instead of 4.1 million. A full reload
  (`POST /bundles/reload {"full": true}`) still compiles everything at once.
- **The Apps page draws without waiting for the internet** (`console_ui.py`). It used to wait for the registries
  (npm, GitHub) to say which versions are the newest before it showed anything: half a second on a good
  connection, four seconds or more on a slow one or without internet. It now shows what is installed and running
  immediately (`GET /api/gateway/apps?latest=false`), then checks for updates and says "Checking for updates…"
  in the toolbar until the answer arrives. When that check fails, the toolbar says "Could not check for
  updates." with the reason, over the cards; when a later refresh fails altogether (the gateway does not
  answer), it says "This list could not be refreshed: what is shown may be out of date." Measured: the page
  draws in 0.01 to 0.1 s instead of 0.6 s (4.1 s with npm unreachable); as the first page after a restart, in
  2.6 s instead of 5.8 s (7.5 s with npm unreachable), the rest being the wait for the gateway and your runtime
  to start. Opening the console straight on the Apps page asked for the list twice at the same time; it now
  asks once, and refreshes asked while one is on its way share a single read after it.
- **What the console is reading shows a spinning wheel with the words for it** (`console.py`, `console_ui.py`,
  `console_skills_mcp.py`, `console_push.py`, `console_triggers.py`). These showed a line of text only, or
  nothing: the Workflows, Runtimes, Skills and MCP tables, the entity roster on its first opening, the provider
  connections, the capability defaults, the Apps, Network, OpenAI API and engines pages, the apps, default
  workflows, skills shelf and Continuum settings, the run, log, artifact and skill windows, an account's keys,
  preferences and activity, the devices and the push forwarder, the gateway's state on Resources. The wheel is
  there before anything is asked, the answer or an error in words replaces it, and a new try after a failure
  shows it again. It stands still for people who asked their system for reduced motion. Not covered: the
  drop-down lists that say "Loading models...", the buttons that say "Checking..." while they refresh a page
  already drawn, and the parts of the Providers, Multimodal and Sandbox pages that AbstractCore and the UI kit
  draw.

### Fixed

- **An entity's window belongs to one entity at a time** (`console.py`). The window is shared by every entity,
  and opening a second one after a first had three defects. It kept the first one's phase, work order, finished
  tasks, instructions preview, mind, voice, the "Dream pass" box, the "Empty phase means no tools" switch and
  what you had typed on screen until each of its own reads answered, and the work order could be saved
  meanwhile: the first entity's task could be given to the second. An answer that arrived late for the first
  entity repainted the second one's window: its tools shown and then saved as the second entity's, its state
  deciding what "Personal time" did to the second, "Intact: nothing was altered." under the second one's name,
  and "Not saved" lines of the first. And a tool box ticked less than half a second before leaving the window
  was never saved. Now every panel shows the wheel when the window opens, everything you can set in it is
  cleared, and the work order field, its buttons, the two switches and the mind and voice choices cannot be
  used until their own read has answered. Every action of the window (work order, tools, awake, personal time,
  freeze, mind, voice, voice sample, instructions, memory index, verify, visit) is tied to the window it was
  started in: its answer changes nothing in another entity's window and asks nothing for it. A box ticked just
  before leaving is saved for the entity it was ticked for.
- **A work order that could not be read can be read again** (`console.py`): "Work order unavailable" now has a
  "Try again" button. The field used to stay locked until the window was closed and opened again.
- **A live read no longer frees a switch whose own action is still running** (`console.py`): the Awake and
  Personal time switches keep their busy state until their action answers, so a second click cannot send the
  action twice.
