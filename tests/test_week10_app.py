"""Week 10 in the application: every run that does not end "ok" says why.

The week 10 harness counts a failure as predictable only when its own trace
flags it (a step with ok False, or `checks_fired` / `call_failures` in the
notes). It found 86% of the application's unsuccessful runs silent, because
the reason sat in a different field each time. No generating model is called.
"""

from __future__ import annotations

import pytest

from app import agents, graph, pipeline, vision

ID = {"invoice_number": "INV-004-LU", "purchase_order": "PO-2026-0452",
      "currency": "EUR"}


@pytest.fixture()
def gate_files(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, "DB_PATH", tmp_path / "approvals.sqlite")
    monkeypatch.setattr(graph, "SUBMITTED", tmp_path / "submitted.jsonl")
    return tmp_path


def _reader(values):
    def read_group(image_path, group, fields, **_):
        return vision.VisionResult(doc="INV", group=group, variant="clean",
                                   fields={f: values.get(f) for f in fields})
    return read_group


def test_an_invoice_held_only_for_its_size_says_so(monkeypatch, gate_files,
                                                   tmp_path):
    """Every check passes, the total is over the limit: before week 10 this
    run was blocked with an empty checks_fired."""
    monkeypatch.setattr(vision, "read_group", _reader(
        {**ID, "net_amount": "2091.40", "vat_amount": "355.54",
         "total_amount": "2446.94"}))
    trace = pipeline.handle("post this", image=tmp_path / "x.png",
                            unattended=True, persist=False)
    fired = trace.notes["checks_fired"]
    assert trace.outcome == "blocked"
    assert any(f.startswith("triage:") for f in fired)
    assert any(f.startswith("approval gate: timeout") for f in fired)


def test_a_planner_refusal_says_so(monkeypatch):
    monkeypatch.setattr(agents, "make_plan",
                        lambda q: agents.Plan(goal=q[:200], steps=[]))
    trace = pipeline.handle("Which form do I use?", route="info",
                            unattended=True, persist=False)
    assert trace.outcome == "refused"
    assert any(f.startswith("plan:") for f in trace.notes["checks_fired"])


def test_a_clean_run_fires_nothing(monkeypatch, gate_files, tmp_path):
    monkeypatch.setattr(vision, "read_group", _reader(
        {**ID, "net_amount": "704.00", "vat_amount": "119.68",
         "total_amount": "823.68"}))
    trace = pipeline.handle("post this", image=tmp_path / "x.png",
                            unattended=True, persist=False)
    assert trace.outcome == "ok"
    assert not trace.notes.get("checks_fired")
