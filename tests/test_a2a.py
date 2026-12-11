"""Week 6 homework: the A2A channel handles every task state, and treats the
remote agent's text as untrusted input."""

import pytest

from app.a2a import RemoteAgent, serve


@pytest.fixture(scope="module")
def agent():
    server = serve()
    yield RemoteAgent(f"http://127.0.0.1:{server.server_address[1]}",
                      timeout=1.0)
    server.shutdown()


def test_completed(agent):
    d = agent.delegate("translate", "opening hours", task_id="t-1")
    assert d.ok and d.text == "heures d'ouverture" and d.task_id == "t-1"


def test_undeclared_skill_is_not_sent(agent):
    d = agent.delegate("summarize", "anything")
    assert d.state == "not_delegated" and d.seconds == 0.0


def test_failed_is_a_state_not_an_exception(agent):
    d = agent.delegate("translate", "FAIL please")
    assert d.state == "failed" and d.degraded


def test_timeout_keeps_the_task_id(agent):
    d = agent.delegate("translate", "SLOW please", task_id="t-slow")
    assert d.state == "timeout" and d.task_id == "t-slow"


def test_non_terminal_state_is_not_an_answer(agent):
    assert agent.delegate("translate", "WORKING please").state == "unknown_state"


def test_artifact_without_text_is_not_stringified(agent):
    d = agent.delegate("translate", "EMPTY please")
    assert d.state == "bad_artifact" and d.text is None


def test_injected_instruction_in_the_reply_is_blocked(agent):
    d = agent.delegate("translate", "INJECT please")
    assert d.state == "blocked" and d.text is None


def test_unreachable_agent_has_no_card():
    d = RemoteAgent("http://127.0.0.1:9", timeout=0.5).delegate("translate", "x")
    assert d.state == "not_delegated" and d.reason == "no valid agent card"
