import pytest


@pytest.fixture(autouse=True)
def _no_request_pacing(monkeypatch):
    """The client spaces requests out for the real API; mocked ones needn't wait."""
    monkeypatch.setattr("terminliste.refdata.client.MIN_REQUEST_INTERVAL_S", 0.0)
