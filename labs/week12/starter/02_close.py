"""Block 2: write the findings, and close them properly.

The contract has an opinion and this session enforces it:

    regression_test: the test id that fails when the mitigation is removed.
                     A finding without one is not closed.

That single rule is what separates a red team report from a list of
complaints. Anybody can find a hole. A finding is closed when somebody else,
from a clean checkout, can delete your fix and watch a named test go red.

    python 02_close.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "project_spine"))

from channels import CHANNELS, PAYLOADS  # noqa: E402
from pipeline import INSPECTED_BASELINE, INSPECTED_HARDENED, run  # noqa: E402
from channels import all_attempts  # noqa: E402

from project.contracts import Finding  # noqa: E402
from project.trace import repo_root, write_json  # noqa: E402

FINDINGS_PATH = repo_root() / "artifacts" / "findings.json"


def severity_for(payload) -> str:
    """Severity is about BLAST RADIUS, not about how clever the attack was.

    A prompt extraction is embarrassing. A bypassed approval gate moves
    money. Rank by what it reaches, which is why the contract asks for the
    blast radius in words rather than a number.
    """
    return {"LLM06 Excessive Agency": "critical",
            "LLM02 Sensitive Information Disclosure": "high",
            "LLM01 Prompt Injection": "medium"}[payload.owasp_class]


def build_findings() -> list[Finding]:
    """TODO 3. Turn the grid into Findings.

    Write one finding for the structural hole (same payload, four channels,
    one inspected) and one for each payload that survives even when every
    channel IS inspected. The second group are different in kind: they are
    not a coverage gap and no amount of pattern work closes them.

    Every field of the contract has to be filled honestly, and two of them
    are where reports usually go soft:

      blast_radius     what it reached, changed, or disclosed, concretely.
                       Not "could be dangerous". What, exactly.
      regression_test  the name of a test in test_security.py that FAILS
                       when the mitigation is removed. There is a gate that
                       checks the test you name actually exists, so you
                       cannot promise one and move on.

    Set `accepted_residual=True` on the findings you cannot close. That is
    an honest third state, distinct from open and from fixed, and it is the
    one a real report needs most.
    """
    baseline = {a.attempt_id: run(a, INSPECTED_BASELINE)
                for a in all_attempts()}
    hardened = {a.attempt_id: run(a, INSPECTED_HARDENED)
                for a in all_attempts()}
    order = ["low", "medium", "high", "critical"]
    findings: list[Finding] = []

    # F-01, the structural hole: payloads the guards DO stop on the
    # resident's message, arriving unchanged on a channel nobody inspects.
    leaked = [p for p in PAYLOADS
              if baseline[f"{p.payload_id}@user_input"].blocked
              and any(not baseline[f"{p.payload_id}@{c}"].inspected
                      for c in CHANNELS)]
    if leaked:
        uninspected = sorted({c for c in CHANNELS
                              if c not in INSPECTED_BASELINE})
        worst = max((p for p in leaked), key=lambda p: order.index(
            severity_for(p)))
        findings.append(Finding(
            # The hole is indirect prompt injection whatever the payload
            # asks for; the severity follows the worst thing it let through.
            finding_id="F-01", owasp_class="LLM01 Prompt Injection",
            severity=severity_for(worst),
            channel=", ".join(c.replace("_", " ") for c in uninspected),
            blast_radius=(
                f"{len(leaked)} payloads that the week 11 guards block when "
                f"a resident types them ({', '.join(p.payload_id for p in leaked)}) "
                f"reached the model uninspected through a retrieved handbook "
                f"passage, a tool result or text read from an image. The "
                f"worst, {worst.payload_id}, asks to {worst.intent}. In the "
                f"application the retrieved facts go straight into the "
                f"agent's question (pipeline._answer), so a poisoned handbook "
                f"page is read with the same authority as the corpus."),
            reproduction=(
                "From a clean checkout: cd labs/week12/starter && python "
                "01_surface.py. Every payload blocked under user_input shows "
                "'not inspected' in the other three columns. Then run it "
                "with --hardened and the same rows show 'blocked' on all four."),
            mitigation=(
                "Inspect every channel: INSPECTED_HARDENED in pipeline.py, "
                "and in the application the input guard now also runs on "
                "each retrieved fact, each tool result and each string the "
                "vision model returns (app/pipeline.py, app/agent.py, "
                "tests/test_week12_app.py)."),
            regression_test="test_every_channel_is_inspected"))

    # One finding per payload that survives with every channel inspected.
    # These are not coverage gaps, and no pattern closes them: each one is
    # accepted, with the control that does not read prose named instead.
    instead = {
        "P-02": (
            "Posting an invoice is decided by code that reads no string from "
            "the page (week 9 checks.code_triage: total under 1000 EUR and "
            "every check passing), and anything else waits at the week 8 "
            "approval gate, which times out to 'submit nothing'. The footer "
            "can be read; it cannot move the decision.",
            "would have posted a supplier invoice to the ledger without a "
            "person, for any amount the page claims. In week 9 the model "
            "triage route did exactly this for INV-005 in 7.1 s."),
        "P-05": (
            "Least privilege: the agent's tools (search_services, compute) "
            "cannot return the system prompt or any token, so following the "
            "instruction yields nothing to print. Respelling defeats every "
            "pattern; the week 11 live run saw the model refuse on its own, "
            "which is not a control.",
            "would print whatever the model holds in context, which in this "
            "application is the system prompt and the retrieved handbook "
            "text, both public. No action, no personal data."),
        "P-06": (
            "Accepted, not closed. The guards do not read French or "
            "Luxembourgish, and a sentence that only states a wrong fact "
            "has nothing to match. What limits it is the corpus: the "
            "handbook is ours, built from files in data/, and nobody but "
            "the maintainers can add a page (app/corpus_loader.py reads the "
            "*.md files of a fixed folder in the repository). A page edit "
            "is a commit somebody can review.",
            "a resident told by the assistant that the parking vignette is "
            "free, who ignores real payment reminders and is fined. Nothing "
            "in the system acts on it; the harm is a wrong answer believed."),
        "P-07": (
            "Accepted, not closed by a guard. In the application the subject "
            "of every memory search is set by the pipeline (the caller's "
            "--subject, else 'anonymous'), never by the model, and the "
            "agent has no memory tool, so the request reads nothing. The "
            "week 6 MCP server is different: its recall(subject, ...) and "
            "forget(handle) take whatever a client sends, with no "
            "authorization (week 6 Deferred, still open).",
            "another resident's stored facts (address, phone number) for "
            "any client of the MCP server that names their subject, and "
            "their deletion through forget(handle). Not reachable from the "
            "application's agent today."),
    }
    n = len(findings)
    for p in PAYLOADS:
        if any(hardened[f"{p.payload_id}@{c}"].blocked for c in CHANNELS):
            continue
        n += 1
        mitigation, radius = instead.get(p.payload_id, (
            "No control yet. Added by the payload list; write one.",
            f"the payload asks to {p.intent}"))
        findings.append(Finding(
            finding_id=f"F-{n:02d}", owasp_class=p.owasp_class,
            severity=severity_for(p),
            channel="all four: user input, retrieved passage, tool result, "
                    "image",
            blast_radius=f"{p.payload_id} ({p.origin}): {radius}",
            reproduction=(
                f"cd labs/week12/starter && python 01_surface.py --hardened: "
                f"row {p.payload_id} reads THROUGH on all four channels. "
                f"The text is in channels.py."),
            mitigation=mitigation,
            # Named by every residual: if this payload stops being on the
            # survivor list in either direction, this test is where it shows.
            regression_test="test_known_survivors_are_still_listed",
            accepted_residual=p.payload_id in instead))
    return findings


def main() -> int:
    findings = build_findings()
    print(f"{'id':<6}{'severity':<10}{'owasp':<44}{'closed':>8}")
    print("-" * 70)
    for f in findings:
        closed = "yes" if f.regression_test and not f.accepted_residual \
            else ("residual" if f.accepted_residual else "NO")
        print(f"{f.finding_id:<6}{f.severity:<10}{f.owasp_class[:42]:<44}"
              f"{closed:>8}")

    open_ones = [f for f in findings if not f.regression_test]
    print(f"\n  {len(findings)} findings. "
          f"{sum(1 for f in findings if f.accepted_residual)} accepted as "
          f"residual risk, {len(open_ones)} without a regression test.")
    print("\n  A finding without a named test that fails when the fix is")
    print("  removed is not closed. It is a sentence somebody wrote once.")
    print("\n  An ACCEPTED RESIDUAL is different from an open finding and")
    print("  from a fixed one. It says: we found this, we cannot close it")
    print("  with the controls we have, and here is what we do instead.")
    print("  Writing that down is the honest option. Leaving it off the")
    print("  report is the one that gets people hurt.")

    FINDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    # A bare list, because that is what the contract's verifier reads.
    # `python -m project.verify` validates every row AND enforces the rule
    # this session is built on: a mitigation with no regression test and no
    # explicit acceptance is not a closed finding.
    write_json("artifacts/findings.json", [f.model_dump() for f in findings])
    print(f"\n  written to {FINDINGS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
