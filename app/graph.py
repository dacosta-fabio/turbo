"""Stage: the human approval gate. Written for the app in week 8.

The irreversible step in this application is submitting a case: it files a
request in the commune's name. That is the one step gated, for the reason
DECISIONS.md week 8 gives: extraction, routing and answering only produce
text a person can still correct, and gating them too would train the
approver to click through.

The gate is week 8's `submit` node with its `interrupt`, in a graph of its
own with a `SqliteSaver` checkpoint (artifacts/approvals.sqlite), so every
decision, including a timeout, is recorded where a second process can find
it. Week 8's rule is kept: above the interrupt, read only. The submission
itself (one line appended to artifacts/submitted_cases.jsonl) happens below
it, after the verdict, so it runs exactly once.

    request_approval(payload, unattended) -> {"verdict", "by", "arguments"}

Who answers:
  * unattended (batch mode, week 10): nobody is coming, so the gate returns
    the timeout default immediately, through the graph so it is recorded.
  * attended, with a terminal: the approver types approve, reject, or edit.
  * attended, with no terminal (piped, scheduled): nobody can answer, so
    the same as unattended.

The timeout default is "timeout", which submits nothing: an unanswered
approval never files a case. The pipeline reports the run as blocked and
the request stays visible for staff. Who that protects: the resident from
a case filed on a misread record, and the commune from acting on something
no person looked at. What it costs: a correct request waits for a person.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, TypedDict

from project.trace import repo_root

DB_PATH = repo_root() / "artifacts" / "approvals.sqlite"
SUBMITTED = repo_root() / "artifacts" / "submitted_cases.jsonl"
TIMEOUT_VERDICT = {"verdict": "timeout", "by": "timeout"}


def _append(a: list, b: list) -> list:
    return a + b


class GateState(TypedDict):
    payload: dict
    verdict: str
    by: str
    arguments: dict
    events: Annotated[list[str], _append]


def submit(state: GateState) -> dict:
    """The gated step. Nothing above the interrupt writes."""
    payload = state["payload"]
    decision = interrupt(payload)

    verdict = decision.get("verdict") or "reject"
    by = decision.get("by", "?")
    arguments = payload.get("arguments", {})
    if verdict == "edit":
        arguments = {**arguments, **(decision.get("arguments") or {})}
    if verdict in ("approve", "edit"):
        # Below the interrupt: runs once, after a person said yes.
        SUBMITTED.parent.mkdir(parents=True, exist_ok=True)
        with SUBMITTED.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "case_id": payload.get("case_id"),
                "action": payload.get("action"),
                "arguments": arguments, "verdict": verdict, "by": by,
                "at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds")}, ensure_ascii=False) + "\n")
    return {"verdict": verdict, "by": by, "arguments": arguments,
            "events": [f"gate:{verdict}:{by}"]}


def _graph(saver):
    graph = StateGraph(GateState)
    graph.add_node("submit", submit)
    graph.add_edge(START, "submit")
    graph.add_edge("submit", END)
    return graph.compile(checkpointer=saver)


def _ask_a_person(payload: dict) -> dict:
    """The approver at a terminal. Shows the exact arguments, never a
    summary, and offers the edit path, because approve-with-one-field-
    changed is the most common real answer."""
    print("\n  APPROVAL NEEDED:", payload.get("action"),
          f"(case {payload.get('case_id')})")
    print("  arguments:", json.dumps(payload.get("arguments"),
                                     ensure_ascii=False))
    print("  evidence: ", payload.get("evidence"))
    if payload.get("degraded"):
        print("  degraded, missing:", payload.get("missing"))
    answer = input("  approve / reject / edit field=value ... > ").strip()
    if answer.startswith("edit"):
        edits = {}
        for pair in answer[4:].split():
            key, _, value = pair.partition("=")
            if key:
                edits[key] = None if value in ("", "null") else value
        return {"verdict": "edit", "by": "terminal", "arguments": edits}
    if answer in ("approve", "a", "yes", "y"):
        return {"verdict": "approve", "by": "terminal"}
    return {"verdict": "reject", "by": "terminal"}


def request_approval(payload: dict, unattended: bool = False) -> dict:
    """Pause at the gate, get a verdict, record it, return it."""
    cfg = {"configurable": {
        "thread_id": f"{payload.get('case_id', 'case')}:{uuid.uuid4().hex[:8]}"}}
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = _graph(saver)
        out = graph.invoke({"payload": payload, "verdict": "", "by": "",
                            "arguments": {}, "events": []}, cfg)
        if "__interrupt__" not in out:          # cannot happen; be loud
            raise RuntimeError("the gate did not pause")
        nobody = unattended or not sys.stdin.isatty()
        resume: dict[str, Any] = (dict(TIMEOUT_VERDICT) if nobody
                                  else _ask_a_person(payload))
        final = graph.invoke(Command(resume=resume), cfg)
    return {"verdict": final["verdict"], "by": final["by"],
            "arguments": final["arguments"]}


# Imported last so the module docstring and the shapes above read first;
# langgraph is only needed once a request reaches the gate.
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402
from langgraph.types import Command, interrupt  # noqa: E402
