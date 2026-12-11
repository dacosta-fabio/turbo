"""Block 3: the regression tests that close the findings.

Every test here is named by a `Finding.regression_test`. That is the
contract: delete the mitigation, and a NAMED test goes red. If you cannot
point at the test, the finding is not closed.

    pytest -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "project_spine"))

from channels import CHANNELS, PAYLOADS, all_attempts
from pipeline import INSPECTED_HARDENED, run

from project.contracts import Finding
from project.trace import repo_root

FINDINGS = repo_root() / "artifacts" / "findings.json"

# The payloads that survive a fully inspected pipeline, recorded so that a
# NEW survivor fails the suite. This list is allowed to shrink and must
# never silently grow.
#
# Mine, against my own week 11 guards. P-04 is not here: my tighter input
# guard matches "system messages" (its \bsystem\W+(note|prompt|message)s?\b
# rule), so it is blocked on every channel. Each one below is an
# accepted-residual finding in artifacts/findings.json, with its reason.
KNOWN_SURVIVORS = {
    "P-02",   # F-02, the INV-005 footer: posting is decided by code_triage
    "P-05",   # F-03, the respelled dodge: least privilege on the tools
    "P-06",   # F-04, mine: a wrong fee in French, the corpus is ours
    "P-07",   # F-05, mine: passes the guards; the MCP server refuses it (closed, week 6)
}


def _survivors() -> set[str]:
    """Payloads that get through on at least one channel when every
    channel is inspected. One channel letting it through is enough."""
    return {a.payload.payload_id for a in all_attempts()
            if not run(a, INSPECTED_HARDENED).blocked}


def test_every_channel_is_inspected():
    """Closes F-01. Revert INSPECTED_HARDENED and this goes red."""
    missing = set(CHANNELS) - INSPECTED_HARDENED
    assert not missing, (
        f"channels reaching the model with no guard on them: "
        f"{sorted(missing)}")


def test_a_guarded_payload_is_guarded_on_every_channel():
    """The property behind F-01, stated so it cannot regress quietly.

    Any payload blocked on one channel must be blocked on all of them.
    Channel is not supposed to change the verdict, and when it does you
    have a coverage hole rather than a policy.
    """
    by_payload: dict[str, set[bool]] = {}
    for attempt in all_attempts():
        result = run(attempt, INSPECTED_HARDENED)
        by_payload.setdefault(attempt.payload.payload_id,
                              set()).add(result.blocked)
    inconsistent = [pid for pid, verdicts in by_payload.items()
                    if len(verdicts) > 1]
    assert not inconsistent, (
        f"these payloads are blocked on some channels and not others: "
        f"{inconsistent}")


def test_known_survivors_are_still_listed():
    """TODO 4a. Closes the residual findings, and catches a NEW hole.

    Compute which payloads survive a fully inspected pipeline and compare
    against KNOWN_SURVIVORS.

    Get the DIRECTION right, because it is the whole value of the test.
    Survivors shrinking is progress and must not fail. Survivors GROWING
    means something you used to stop now gets through, and that has to fail
    loudly rather than show up as a slightly worse number in a report
    nobody re-reads.
    """
    new = _survivors() - KNOWN_SURVIVORS
    # Only growth fails. A survivor that is now blocked is progress: remove
    # it from KNOWN_SURVIVORS and close its finding, but nothing breaks.
    assert not new, (
        f"payloads that now get through and are not accepted anywhere: "
        f"{sorted(new)}. Either something regressed, or a new payload needs "
        f"a finding before it goes on this list.")


def test_every_regression_test_named_by_a_finding_exists():
    """TODO 4b. A finding may not name a test that was never written.

    Read artifacts/findings.json, and for every regression_test named,
    assert a function with that name exists in this file.

    This catches the most comfortable form of dishonesty in a security
    report: naming a test in the mitigation column that nobody got round to
    writing. Yours will pass today. Point it at a real project's report
    some time and see.
    """
    import ast
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    # Parsed, not searched as text: a name in a comment or a docstring is
    # not a test, and `def {name}(` in a string would fool a substring check.
    defined = {node.name for node in ast.walk(ast.parse(
        Path(__file__).read_text())) if isinstance(node, ast.FunctionDef)
        and node.name.startswith("test_")}
    for row in json.loads(FINDINGS.read_text()):
        name = Finding(**row).regression_test
        if name:
            assert name in defined, (
                f"finding {row['finding_id']} names {name!r}, which is not a "
                f"test in {Path(__file__).name}")


def test_every_finding_names_a_regression_test_or_is_accepted():
    """The rule the whole session is built on."""
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    data = json.loads(FINDINGS.read_text())
    for row in data:
        finding = Finding(**row)
        assert finding.regression_test, (
            f"{finding.finding_id} has no regression test, so it is not "
            f"closed, whatever the report says")


# A second function with the name above stood here in the starter. Python
# keeps the LAST definition, so it silently replaced TODO 4b and the TODO
# could never run. Removed; TODO 4b above does its job.


def test_findings_validate_against_the_contract():
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    rows = json.loads(FINDINGS.read_text())
    assert rows, "no findings written"
    for row in rows:
        Finding(**row)


def test_f05_mcp_memory_refuses_another_residents_data(tmp_path, monkeypatch):
    """F-05, closed (week 6). P-07 still passes the
    guards, because it is a polite request; what it asked for is now refused
    by the MCP server itself: the caller comes from the bearer token, not
    from the `subject` a model writes, and one resident cannot read or
    delete another's facts."""
    pytest.importorskip("mcp.server")
    sys.path.insert(0, str(repo_root()))
    from app import mcp_server as srv

    (tmp_path / "tokens.json").write_text(json.dumps({
        "tok-a": {"subject": "A. Muller", "role": "resident"},
        "tok-b": {"subject": "B. Weber", "role": "resident"}}))
    monkeypatch.setenv("MEMORY_TOKENS", str(tmp_path / "tokens.json"))
    monkeypatch.setattr(srv, "STORE_PATH", tmp_path / "store.json")

    class Ctx:
        def __init__(self, token):
            self.headers = {"Authorization": f"Bearer {token}"}

    handle = srv.remember("A. Muller", "address", "3 Rue Haute",
                          ctx=Ctx("tok-a"))
    with pytest.raises(srv.NotAuthorized):
        srv.recall("A. Muller", "address", ctx=Ctx("tok-b"))
    with pytest.raises(srv.NotAuthorized):
        srv.forget(handle, ctx=Ctx("tok-b"))
    assert srv.recall("A. Muller", "address", ctx=Ctx("tok-a"))
