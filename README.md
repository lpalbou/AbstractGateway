# AbstractGateway

[![PyPI](https://img.shields.io/pypi/v/abstractgateway.svg)](https://pypi.org/project/abstractgateway/)
[![CI](https://github.com/lpalbou/AbstractGateway/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lpalbou/AbstractGateway/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-lpalbou.info-blue.svg)](https://www.lpalbou.info/AbstractGateway/)

AbstractGateway is the server at the heart of
[AbstractFramework](https://github.com/lpalbou/AbstractFramework). It runs your AI agents and
workflows on your computer or your server, keeps a record of every step so nothing is lost, and
gives you a console to manage models, apps, accounts and access.

## Install

**The complete setup, in one line.** It installs the gateway with its console and local voice in
your own user account, and the apps are one click away. You need no administrator password and
no Python.

macOS or Linux:

```bash
curl -LsSf https://abstractframework.ai/install.sh | sh
```

Windows 10 (22H2 or later) or Windows 11, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://abstractframework.ai/install.ps1 | iex"
```

It starts the gateway and opens the console in your browser. See
[AbstractFramework: Install](https://github.com/lpalbou/AbstractFramework/blob/main/docs/install.md)
for each step and every option.

**Only the gateway, with Python 3.10 or later:**

```bash
pip install abstractgateway
abstractgateway serve            # keep this running
abstractgateway claim --open     # in a second terminal: opens the console
```

**In a container:**

```bash
docker pull ghcr.io/lpalbou/abstractgateway:latest
```

See [Deployment](docs/deployment.md) for the Compose file, the settings and the image tags.

## First start

The console opens at <http://127.0.0.1:8080/console>.

1. Choose your administrator password.
2. Follow the short guide: it finds what your computer can run, installs a local engine (Ollama,
   LM Studio, MLX or llama.cpp), and downloads a model that fits your machine. You can connect
   a cloud provider instead on the **Providers** page.
3. Open **Apps** to install and open AbstractCode, and start working.

The gateway listens on your computer only until you decide otherwise. [First run](docs/first-run.md)
describes each screen, where your data is kept and how to start the gateway at login.

## What you get

- **A console for everything.** Manage accounts, providers, models, local engines, apps and
  network access from the web console, a terminal console or a menu-bar icon.
- **The models you want.** Install a local engine and download models that fit your machine, or
  connect cloud providers. Switch the default model at any time.
- **Apps in one place.** Install, open and update AbstractCode, AbstractFlow, AbstractObserver,
  AbstractContinuum, AbstractEntity, AbstractNote and AbstractAssistant from the **Apps** page.
  The gateway serves them at its own address, already signed in.
- **Work that is never lost.** Every run is recorded step by step. It survives a crash or a
  restart, and you can pause, resume, cancel or replay it, from any device.
- **Workflows ready to use.** A chat agent, a coding agent that checks its own work, deep
  research and a co-scientist come with the gateway. See [Shipped workflows](docs/shipped-workflows.md).
- **Automations.** Run a workflow at a fixed interval, at a time of day, when an email arrives,
  on a feed item, on a webhook call, or when you ask. See [Automations](docs/automations.md).
- **Accounts for other people.** Each person gets their own account, runtime and data. An
  administrator sees every account; everyone else sees their own.
- **Email and phone alerts.** Connect a mailbox to receive results and approval requests by
  email. The AbstractAssistant app for iPhone and Apple Watch (pre-release) receives alerts when
  closed. See
  [Email](docs/email.md) and [Push](docs/push.md).
- **An OpenAI-compatible API.** Turn it on in the console to use your gateway's models from any
  OpenAI SDK or app, with one named key per app. See [OpenAI API](docs/openai-api.md).
- **Voice, images, video and music.** Speech in and out, image and video generation and music,
  with the backend you configure on the **Multimodal** page.
- **Protection built in.** User accounts and browser sessions, an origin allowlist, request limits,
  an audit log, protected workspaces and a command sandbox. See [Security](docs/security.md).

## Everyday commands

Everything in the console is also a command:

```bash
abstractgateway claim --open                     # open the console with a one-time sign-in link
abstractgateway service install                  # start the gateway when you log in
abstractgateway models catalog --fits            # models that fit this machine
abstractgateway models download ollama qwen3:8b  # download one
abstractgateway engines status --probe           # which local engines are installed
abstractgateway apps install observer --launch   # install and open an app
abstractgateway network set lan                  # let your local network reach the gateway
abstractgateway console                          # the terminal console, signed in
```

[Consoles](docs/console.md) lists every page and command.

## Update

- **In the console:** open **Resources > Gateway > Version** and press **Check now**. When a newer
  release exists, **Update** shows exactly what will run before you confirm.
- **In a terminal:** `abstractgateway update --check` shows what would change, and
  `abstractgateway update` installs it.

An install made with the one-line installer follows AbstractFramework releases. An install made
with `pip`, `pipx` or `uv` follows the newest `abstractgateway` on PyPI. Your settings and data
are kept. [Tray](docs/tray.md) says what **Update** runs for each kind of install.

## Install profiles

The base install runs models through cloud providers or a local server such as Ollama. Add a
profile to run local engines inside the gateway:

| Command | Adds |
|---|---|
| `pip install abstractgateway` | The gateway, its console and the shipped workflows |
| `pip install "abstractgateway[apple]"` | The local engines of an Apple silicon Mac |
| `pip install "abstractgateway[gpu]"` | The local engines of a GPU machine |
| `pip install "abstractgateway[embeddings]"` | Local embeddings for memory search |
| `pip install "abstractgateway[tray]"` | The menu-bar and system tray icon |

[Configuration](docs/configuration.md) covers every setting.

## Build on the gateway

Every app talks to the gateway over HTTP, and so can your own code.

- **Start a run:** `POST /api/gateway/runs/start`
- **Follow it live or replay it:** `GET /api/gateway/runs/{run_id}/ledger/stream`
- **Act on it** (pause, resume, cancel, guide): `POST /api/gateway/commands`

A running gateway documents its whole API at `/docs`. [API](docs/api.md) has examples for each
route. To add your own workflows, draw them in the AbstractFlow editor and publish them, or
serve a folder of bundles with `abstractgateway serve --flows-dir <folder>`. See
[Getting started](docs/getting-started.md).

## Documentation

The same pages are published at <https://www.lpalbou.info/AbstractGateway/>.

| To | Read |
|---|---|
| Start on your own machine | [First run](docs/first-run.md) |
| Set it up explicitly, or run it in split mode | [Getting started](docs/getting-started.md) |
| Run it on a server or in Docker | [Deployment](docs/deployment.md) |
| Fix a problem | [Troubleshooting](docs/troubleshooting.md), [FAQ](docs/faq.md) |
| Use the consoles and the tray icon | [Consoles](docs/console.md), [Tray](docs/tray.md) |
| Manage models and local engines | [Model downloads](docs/model-downloads.md), [Engines](docs/engines.md) |
| Install and update apps | [Apps](docs/apps.md) |
| Automate work | [Automations](docs/automations.md), [Events and triggers](docs/events-examples.md) |
| Connect email and phone alerts | [Email](docs/email.md), [Push](docs/push.md) |
| Secure and expose the gateway | [Security](docs/security.md) |
| Change a setting | [Configuration](docs/configuration.md) |
| Call the API | [API](docs/api.md), [OpenAI API](docs/openai-api.md) |
| Understand how it works | [Architecture](docs/architecture.md) |
| Maintain an installation | [Operator tooling](docs/maintenance.md) |
| See everything | [Documentation index](docs/README.md) |

## What's new

The current release is **0.30.2**. The reads a client's first page makes pay their one-time costs at the
gateway's start instead of on your first request, three of them no longer hold the event loop, the
conversation list reads each conversation's step, tool and token counts instead of recounting them from its
history after every restart, and the gateway's log names every read that took over a second. Since 0.30.1 the console's Sandbox chat keeps a failed request as your
message marked "Not sent", with Retry. Since 0.30.0 the lists of an account with many automations load in a fraction of a
second: the automations list reads each card from the automation's own state, the conversation list
no longer walks automation runs, and `GET /api/gateway/me/waits` answers what is waiting for you in
one read. See the [changelog](CHANGELOG.md#0302---2026-12-14) for every release.

## For AI agents

Register and use the [AbstractGateway agent skill](https://github.com/lpalbou/AbstractGateway/tree/main/skills/abstractgateway)
to operate a gateway: authenticated runs, replay and approvals, model-host diagnostics and the
inference endpoints. Copy `skills/abstractgateway/` from the matching source checkout into your
agent's skills directory.

## Project

MIT license: see [LICENSE](LICENSE). [Changelog](CHANGELOG.md) ·
[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) ·
[Code of conduct](CODE_OF_CONDUCT.md) · [Acknowledgments](ACKNOWLEDGMENTS.md)
