import logging
from contextlib import contextmanager

from langchain_core.callbacks import UsageMetadataCallbackHandler

from app.config import Settings
from app.infrastructure.observability import LangfuseObservability


def test_observability_disabled_without_keys(caplog):
    with caplog.at_level(logging.INFO):
        obs = LangfuseObservability(Settings(_env_file=None))
        assert not obs.enabled and obs.callbacks() == []
        with obs.trace(
            name="run.start", thread_id="t", run_id="r", actor="analyst", segment=1, input={}
        ) as handle:
            handle.finish({"status": "completed"})
        obs.flush()
    assert handle.trace_id is None
    assert sum("Langfuse no está configurado" in r.message for r in caplog.records) == 1
    assert any("r" in r.message and "run.start" in r.message for r in caplog.records)


def test_extra_callbacks_are_returned_even_when_disabled():
    marker = UsageMetadataCallbackHandler()
    obs = LangfuseObservability(Settings(_env_file=None), extra_callbacks=[marker])
    assert obs.callbacks() == [marker] and obs.client is None


def test_extra_metadata_tags_and_environment_reach_propagate_attributes(monkeypatch):
    captured: dict = {}

    @contextmanager
    def fake_propagate(**kwargs):
        captured.update(kwargs)
        yield

    class FakeSpan:
        trace_id = "trace-1"

        def update(self, **_):
            return None

    class FakeClient:
        @contextmanager
        def start_as_current_observation(self, **_):
            yield FakeSpan()

    monkeypatch.setattr("app.infrastructure.observability.propagate_attributes", fake_propagate)
    monkeypatch.setattr("app.infrastructure.observability.Langfuse", lambda **_: FakeClient())
    settings = Settings(
        _env_file=None,
        langfuse_public_key="pk",
        langfuse_secret_key="sk",
    )
    obs = LangfuseObservability(
        settings,
        extra_metadata={"scenario": "E01"},
        extra_tags=["eval"],
        environment="eval",
    )
    with obs.trace(
        name="run.start", thread_id="t", run_id="r", actor="analyst", segment=1, input={}
    ) as handle:
        pass
    assert handle.trace_id == "trace-1"
    assert captured["tags"] == ["investigator", "eval"] and captured["environment"] == "eval"
    assert captured["metadata"]["scenario"] == "E01" and captured["metadata"]["run_id"] == "r"
