from types import SimpleNamespace
import sys

from itsm.main import serve_web


def test_serve_web_without_console_stream_uses_no_uvicorn_log_config(monkeypatch):
    captured = {}

    def fake_run(app, **kwargs):
        captured.update(kwargs)

    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=fake_run))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    args = SimpleNamespace(
        host="127.0.0.1", port=18011, ssl_certfile="", ssl_keyfile=""
    )
    assert serve_web(args, config=None) == 0
    assert captured["log_config"] is None
    assert captured["log_level"] == "warning"
