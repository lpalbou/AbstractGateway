# 1218 — The Models tab lists a capability plugin's models that are not installed

> Package: AbstractGateway (console Models tab: `console_catalog.py`; `GET /api/gateway/models/catalog`)
> Type: product gap
> Status: proposed
> Created: 2026-12-04
> Priority: P2
> Labels: console, models, music, downloads

## Summary

The console's Models tab draws `GET /api/gateway/models/catalog` (AbstractCore `model_catalog_v1`:
`console_catalog.py:1119` for a search, `:1145` for one repository's builds). That catalog does not carry the
models a capability plugin declares (AbstractCore `CapabilityRegistry.declared_models`, with their download
plans), so a music model that is not on this machine is absent: the MiniMax-Music3 4-bit and source packages and
the Stable Audio 3 models are not listed there; an installed one appears only as a discovered Hugging Face folder.
Since AbstractCore 2.43.0 and AbstractGateway 0.27.0 such a model can be downloaded (`POST /models/download`
with `{"provider": "minimax-music3", "artifact": "AbstractFramework/minimax-music3-4bit"}`, the plan and its size
from the plugin), but the only console control for it is the Weights cell of Multimodal > Outputs > Music, after
saving that model as the default route. The Sandbox's Model picker lists every declared model
(`GET /audio/music/models`), without a download action.

Evidence: reviewer pass 10 (2026-12-04) and `GET /api/gateway/audio/music/models?provider=minimax-music3`, which
answers the three MiniMax models with `downloaded` and `download_size_bytes`, while `/models/catalog?q=minimax`
answers only the installed 8-bit folder.

## Scope

List a capability plugin's declared models on the Models tab (one card per model, under its backend), from the
runtime's `declared_models` rows (`downloaded`, `download.size_bytes`), with the tab's existing download, delete and
progress controls: the request bodies are the ones above and `POST /models/delete-download` with the backend's
short name. No list of backends or models in the console. Decide with the AbstractCore catalog owner whether
`model_catalog_v1` carries these rows itself (one catalog) or the console joins two routes.

## Validation

With AbstractMusic installed and only the 8-bit MiniMax package on disk, the Models tab shows the 4-bit and source
models as not downloaded with their sizes; a download from the card runs with progress (dry run in tests, fake
cache) and the card turns downloaded; a delete is refused while the model is loaded in the model host.
