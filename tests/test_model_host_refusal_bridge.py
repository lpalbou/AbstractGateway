"""A refusal crosses the model host as a refusal (AbstractCore's refusal contract).

`abstractgateway serve` runs models in the model host child: an exception raised there
reaches the gateway through `model_host_child._error` (child side), a pickle (the wire)
and `_Exchange._finish` (gateway side). An exception that does not survive pickling
travels as `ModelHostRemoteError`; pickling drops `__cause__`. Either way the refusal
contract (`request_refused`, `named_by`, `named_by_source`, read with AbstractCore's
`refusal_attributes`) must arrive, or the runtime types a refused request as a generation
failure: retried three times and answered 500 instead of 400.

The far side is judged by what the runtime reads: `capability_failure_details`.
"""

from __future__ import annotations

import os
import pickle
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from abstractgateway import model_host as mh
from abstractgateway.model_host_child import _error
from abstractruntime.integrations.abstractcore.capability_failures import capability_failure_details

pytestmark = pytest.mark.basic


def _across(exc: BaseException) -> BaseException:
    """`exc` raised in the child, as the gateway receives it."""
    try:
        raise exc
    except BaseException as raised:  # noqa: BLE001 - the child answers every failure
        message = _error(raised)
    received = pickle.loads(pickle.dumps(message, protocol=pickle.HIGHEST_PROTOCOL))
    exchange = SimpleNamespace(what={})
    with pytest.raises(BaseException) as info:
        mh._Exchange._finish(exchange, received)
    return info.value


class _Unpicklable(RuntimeError):
    """A plugin's refusal that cannot be pickled (a required constructor argument)."""

    request_refused = True

    def __init__(self, message: str, *, why: object) -> None:
        super().__init__(message)
        self.why = why
        self.named_by = "request"
        self.named_by_source = "model"
        self._lock = threading.Lock()  # unpicklable


class _Refusal(ValueError):
    pass


def test_abstractcores_own_refusal_arrives_as_a_refusal() -> None:
    from abstractcore.capabilities.backend_selectors import selection_refusal

    exc = selection_refusal(
        "music", "'minimax-music4' is not a registered music backend.", named_by="stored_route", named_by_source="output.music"
    )
    details = capability_failure_details(_across(exc))
    assert details["failure_kind"] == "request_refused"
    assert (details.get("named_by"), details.get("named_by_source")) == ("stored_route", "output.music")
    assert "'minimax-music4' is not a registered music backend." in details["message"]


def test_an_unpicklable_refusal_arrives_as_a_refusal() -> None:
    far = _across(_Unpicklable("model x runs on another backend", why=object()))
    assert isinstance(far, mh.ModelHostRemoteError)
    details = capability_failure_details(far)
    assert details["failure_kind"] == "request_refused"
    assert (details.get("named_by"), details.get("named_by_source")) == ("request", "model")
    assert "model x runs on another backend" in details["message"]
    # And it survives a second hop (the runtime's own pickling of the failure).
    again = pickle.loads(pickle.dumps(far))
    assert capability_failure_details(again)["failure_kind"] == "request_refused"


def test_a_picklable_exception_whose_only_refusal_is_its_cause_arrives_as_a_refusal() -> None:
    inner = _Refusal("not a registered backend")
    inner.request_refused = True
    inner.named_by = "host"
    inner.named_by_source = "music_backend"
    outer = RuntimeError("music: not a registered backend")
    outer.__cause__ = inner
    far = _across(outer)
    # The exception that travels reads as the refusal itself (pickling drops the cause).
    assert type(far) is RuntimeError and getattr(far, "request_refused", None) is True
    details = capability_failure_details(far)
    assert details["failure_kind"] == "request_refused"
    assert (details.get("named_by"), details.get("named_by_source")) == ("host", "music_backend")


def test_a_refusal_two_causes_down_arrives_as_a_refusal() -> None:
    inner = _Refusal("not a registered backend")
    inner.request_refused = True
    inner.named_by = "host"
    inner.named_by_source = "music_backend"
    middle = RuntimeError("middle")
    middle.__cause__ = inner
    outer = RuntimeError("music: not a registered backend")
    outer.__cause__ = middle
    details = capability_failure_details(_across(outer))
    assert details["failure_kind"] == "request_refused"
    assert (details.get("named_by"), details.get("named_by_source")) == ("host", "music_backend")


class _UnpicklableFailure(RuntimeError):
    def __init__(self, message: str, *, why: object) -> None:
        super().__init__(message)
        self._lock = threading.Lock()


@pytest.mark.parametrize("exc", [RuntimeError("CUDA out of memory"), _UnpicklableFailure("device lost", why=None)])
def test_a_failure_that_is_not_a_refusal_stays_a_generation_failure(exc) -> None:
    far = _across(exc)
    details = capability_failure_details(far)
    assert details["failure_kind"] == "generation_failed"
    assert "named_by" not in details
    assert getattr(far, "request_refused", None) is not True


@pytest.mark.skipif(os.name != "posix", reason="the model host child tests run on POSIX (test_model_host_rpc.py)")
def test_a_music_refusal_raised_in_a_real_model_host_child_reads_as_refused(tmp_path: Path) -> None:
    """Through a real child (`ModelHostSupervisor`, AbstractRuntime's local client in it, no weights):
    a music request naming a backend no plugin registers is refused there and read as refused here."""
    from model_host_fakes import FakeOpenAIServer

    with FakeOpenAIServer() as fake:
        sup = mh.ModelHostSupervisor(tmp_path / "data", nice=0, backoff_s=(0.1,)).start()
        try:
            from abstractruntime import FileArtifactStore

            client = mh.ModelHostClient(sup, kind="local", ctor=dict(
                provider="openai-compatible", model="fake-model",
                llm_kwargs={"base_url": fake.base_url, "api_key": "fake-key"},
                artifact_store=FileArtifactStore(tmp_path / "artifacts")))
            with pytest.raises(BaseException) as info:
                client.generate(prompt="a song", params={"output": {"modality": "music", "provider": "minimax-music4"}})
        finally:
            sup.stop()
    details = capability_failure_details(info.value)
    assert details["failure_kind"] == "request_refused", details
    assert "minimax-music4" in details["message"]
