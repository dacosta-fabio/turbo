"""Week 8 in the application: the retry ladder and the approval gate.

No model, no network. The gate is resumed programmatically, which is how a
test proves it fired with no human present.
"""

from __future__ import annotations

import json

import pytest

from app import graph, retry
from app.faults import ContractDrift, ServerError

PAYLOAD = {"action": "submit_case", "case_id": "T-1",
           "arguments": {"category": "hardware", "urgency": "standard",
                         "due_date": None, "quote": "broken"},
           "evidence": ["broken"], "degraded": False, "missing": []}


@pytest.fixture()
def gate_files(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, "DB_PATH", tmp_path / "approvals.sqlite")
    monkeypatch.setattr(graph, "SUBMITTED", tmp_path / "submitted.jsonl")
    return tmp_path


def _submitted(tmp_path):
    path = tmp_path / "submitted.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_unattended_gate_fires_and_submits_nothing(gate_files):
    decision = graph.request_approval(PAYLOAD, unattended=True)
    assert decision["verdict"] == "timeout"
    assert decision["by"] == "timeout"
    assert _submitted(gate_files) == []
    assert (gate_files / "approvals.sqlite").exists()   # it was recorded


def test_approve_submits_exactly_once(gate_files, monkeypatch):
    monkeypatch.setattr(graph.sys.stdin, "isatty", lambda: True,
                        raising=False)
    monkeypatch.setattr(graph, "_ask_a_person",
                        lambda p: {"verdict": "approve", "by": "test"})
    decision = graph.request_approval(PAYLOAD, unattended=False)
    assert decision["verdict"] == "approve"
    rows = _submitted(gate_files)
    assert len(rows) == 1 and rows[0]["case_id"] == "T-1"


def test_edit_changes_one_field_and_keeps_the_rest(gate_files, monkeypatch):
    monkeypatch.setattr(graph.sys.stdin, "isatty", lambda: True,
                        raising=False)
    monkeypatch.setattr(graph, "_ask_a_person", lambda p: {
        "verdict": "edit", "by": "test", "arguments": {"urgency": "urgent"}})
    decision = graph.request_approval(PAYLOAD, unattended=False)
    assert decision["arguments"]["urgency"] == "urgent"
    assert decision["arguments"]["category"] == "hardware"
    assert _submitted(gate_files)[0]["arguments"]["urgency"] == "urgent"


def test_drift_is_never_retried():
    calls = []

    def fn():
        calls.append(1)
        return {"amount_eur": 60.0}

    def validate(value):
        raise ContractDrift("renamed")

    res = retry.call_with_policy(fn, policy=retry.StepPolicy(
        attempts=3, base_delay=0.0), validate=validate)
    assert len(calls) == 1 and not res.ok and res.outcome == "degraded"


def test_transient_error_is_retried_then_falls_back():
    calls = []

    def fn():
        calls.append(1)
        raise ServerError("500")

    res = retry.call_with_policy(fn, policy=retry.StepPolicy(
        attempts=3, base_delay=0.0), fallback=lambda: "cached")
    assert len(calls) == 3
    assert res.ok and res.used_fallback and res.value == "cached"


def test_an_auth_failure_is_not_retryable():
    class AuthenticationError(Exception):
        pass

    assert not retry.is_retryable(AuthenticationError("401"))
    assert retry.is_retryable(type("APITimeoutError", (Exception,), {})())
