"""`serve --run-index trusted|verify` (gateway load 2026-10-26; trusted is the default since 2026-12-12,
backlog 1195): the store is built with `trust_index` accordingly, and the health body says the mode."""

from __future__ import annotations

import pytest

from abstractgateway import stores


def test_trusted_is_the_default_and_the_store_follows_the_mode(tmp_path, monkeypatch):
    import abstractgateway.cli as cli
    from abstractruntime.storage.json_files import JsonFileRunStore

    # The serve flag's default, and the mode named by nothing.
    seen = {}

    def record(mode, source="serve"):
        seen["mode"] = mode
        raise SystemExit(0)  # stop before the server starts

    monkeypatch.setattr(stores, "set_run_index_mode", record)
    with pytest.raises(SystemExit):
        cli.main(["serve", "--no-tray"])
    assert seen["mode"] == "trusted"
    monkeypatch.undo()
    stores.set_run_index_mode(None)
    assert stores.run_index_mode() == "trusted"
    built0 = stores.build_file_stores(base_dir=tmp_path / "default")
    inner0 = getattr(built0.run_store, "inner", None) or getattr(built0.run_store, "_inner", None)
    assert isinstance(inner0, JsonFileRunStore) and inner0._trust_index is True

    stores.set_run_index_mode("verify")
    assert stores.run_index_mode() == "verify"
    built = stores.build_file_stores(base_dir=tmp_path)
    inner = getattr(built.run_store, "inner", None) or getattr(built.run_store, "_inner", None) or getattr(built.run_store, "store", None)
    assert isinstance(inner, JsonFileRunStore)
    assert inner._trust_index is False
    stores.set_run_index_mode("trusted")
    built2 = stores.build_file_stores(base_dir=tmp_path / "b")
    inner2 = getattr(built2.run_store, "inner", None) or getattr(built2.run_store, "_inner", None) or getattr(built2.run_store, "store", None)
    assert inner2._trust_index is True


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        stores.set_run_index_mode("maybe")
    assert stores.run_index_mode() in ("verify", "trusted")
