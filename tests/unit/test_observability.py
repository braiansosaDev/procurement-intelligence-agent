import logging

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
