import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from triage.models import LLMTriage  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, data=None, text=""):
        self.status_code = status_code
        self._data = data or {}
        self.text = text

    def json(self):
        return self._data


class FakeSession:
    """Records POST calls instead of sending them."""

    def __init__(self, response: FakeResponse | None = None):
        self.response = response or FakeResponse()
        self.calls: list[dict] = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return self.response


class FakeAnthropic:
    """Stands in for anthropic.Anthropic: returns a canned parse() result."""

    def __init__(self, parsed=None, stop_reason="end_turn"):
        self.kwargs = None

        def parse(**kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed)

        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=parse))


@pytest.fixture
def llm_answer() -> LLMTriage:
    return LLMTriage(
        title="VPN down for the Joensuu office",
        summary="Nobody in the Joensuu office can connect to the VPN.",
        ticket_type="incident",
        category="network",
        impact="high",
        urgency="high",
        language="en",
        affected_system="VPN",
        suggested_reply="Thanks, we are looking into the VPN outage.",
        confidence="high",
        reasoning="Whole office blocked.",
    )
