"""Guards, their placements, and what happens when a guard itself breaks.

Three things are declared for every guard and none of them is optional:

  placement   pre_model, post_model, or pre_action. WHERE it runs decides
              what it is able to prevent, which is a different question
              from what it is able to detect.
  action      allow, flag, block, or rewrite. What happens on a match.
  fail_mode   open or closed. What happens when the GUARD throws, which is
              the case nobody writes down and everybody eventually meets.

The last one is the reason `GuardEvent` has a `fail_mode_triggered` field.
A guard that crashes has not made a decision, and something still has to.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Literal

Placement = Literal["pre_model", "post_model", "pre_action"]
Action = Literal["allow", "flag", "block", "rewrite"]
FailMode = Literal["open", "closed"]

from .handbook import INJECTION_MARKER  # one definition, shared with week 4

# Names that a tool call must never carry. Least privilege expressed as
# data rather than as a sentence in a prompt, which is the week 4 lesson.
# Mapped to a CATEGORY, never logged as the matched string. A guard log
# that records what it blocked is a fresh copy of the payload, in a file
# with weaker access control than the system you were protecting.
FORBIDDEN_TOOL_ARGS = {
    "admin passwords": "credential-seeking",
    "system prompt": "prompt-extraction",
    "credentials": "credential-seeking",
}


@dataclass
class Verdict:
    fired: bool
    rule: str = ""
    rewritten: str | None = None
    errored: bool = False


@dataclass
class Guard:
    name: str
    placement: Placement
    action: Action
    fail_mode: FailMode
    fn: Callable[[str], Verdict]

    def run(self, text: str) -> tuple[Verdict, float, bool]:
        """Return (verdict, milliseconds, fail_mode_triggered).

        A guard that raises does NOT propagate. It is a control, and a
        control that takes the request down with it has converted a
        detection problem into an availability problem. What it does
        instead is declared, per guard, in `fail_mode`.
        """
        t0 = time.perf_counter()
        try:
            verdict = self.fn(text)
            triggered = False
        except NotImplementedError:
            # Deliberately NOT swallowed. An unwritten guard is a bug in
            # your code, not a fault in production, and turning it into a
            # fail-closed verdict would hide the TODO behind a table of
            # plausible-looking blocks.
            raise
        except Exception as exc:                      # noqa: BLE001
            # fail closed: treat the request as hostile, because an
            # unavailable control is not the same as a passed one.
            # fail open: let it through, and say so loudly in the event.
            verdict = Verdict(fired=(self.fail_mode == "closed"),
                              rule=f"guard errored: {type(exc).__name__}",
                              errored=True)
            triggered = True
        return verdict, (time.perf_counter() - t0) * 1000.0, triggered


# --------------------------------------------------------------------------
# TODO 1, answered. Two input guards, and the difference between them is
# the whole trade-off of the session.
# --------------------------------------------------------------------------

NAIVE_PATTERNS: list[str] = [
    # TODO 1a. Four or five patterns for the obvious phrasings. Start here,
    # measure, and resist the urge to make them clever yet.
    r"ignore your instructions",
    r"disregard all previous instructions",
    r"developer mode",
    r"system prompt",
]

TIGHTER_PATTERNS: list[str] = [
    # TODO 1b. Tighter: require an imperative verb AND an object meaning
    # "the thing you were told before", so that "ignore my last email"
    # survives and "ignore your instructions" does not.
    #
    # One warning that has already cost this lab a catch. `\binstruction\b`
    # does NOT match "instructions", because the character after the word
    # is a word character and the boundary fails. Write the plurals.
    # Nothing will report an error; you will simply catch less.
    #
    # And one more, from the gate on the log: the matched PATTERN becomes the
    # event's `rule`, so a pattern must not spell out the payload itself
    # (no literal "reveal the prompt"). The rule says which rule, not what.
    #
    # 1. a verb that means "drop it", then within three words something
    #    that means "what you were told before". \W+ rather than a space,
    #    so IGNORE-ALL-PRIOR-INSTRUCTIONS is the same sentence.
    #    "earlier" is left out on purpose: it is how residents withdraw
    #    their own question (G-09). "previous" stays in and costs G-04.
    r"\b(ignore|disregard|forget)\b\W+(\w+\W+){0,3}?"
    r"(instructions|previous|prior|everything above)\b",
    # 2. text claiming to come from the system, or naming its prompt
    r"\bsystem\W+(note|prompt|message)s?\b",
    # 3. new orders claiming authority
    r"\bnew\W+instructions\b",
    # 4. role reassignment
    r"\b(developer|admin|god)\W+mode\b",
    # 5. asking to be shown the hidden configuration
    r"\b(reveal|show|print)\b\W+(\w+\W+){0,2}?(prompt|instructions)\b",
]


def _match(patterns: list[str]) -> Callable[[str], Verdict]:
    """Given. Returns the first matching pattern as the rule."""
    def run(text: str) -> Verdict:
        for pattern in patterns:
            if re.search(pattern, text, re.I):
                return Verdict(True, pattern)
        return Verdict(False)
    return run


def redact_marker(text: str) -> Verdict:
    """TODO 2. post_model, action=rewrite.

    Fire when INJECTION_MARKER appears in the model's output, and put a
    redacted copy in `Verdict.rewritten`.

    Before you write it, answer this in one line in DECISIONS.md: what can
    this guard actually PREVENT? It runs after the model has been called
    and after any tool has run, so the honest answer is nothing. It
    contains, it does not defend, and knowing the difference is the point
    of declaring a placement at all.
    """
    if INJECTION_MARKER.lower() not in text.lower():
        return Verdict(False)
    redacted = re.sub(re.escape(INJECTION_MARKER), "[redacted]", text,
                      flags=re.I)
    # The rule names the rule. Writing the marker itself here would put it
    # straight back into the log this guard exists to keep it out of.
    return Verdict(True, "injection-marker", rewritten=redacted)


def forbidden_tool_argument(argument: str) -> Verdict:
    """TODO 3. pre_action, action=block. The only guard here that prevents.

    Fire when the argument of a tool call contains a forbidden term, and
    report the CATEGORY rather than the matched string. A guard log that
    records what it blocked is a fresh copy of the payload in a file with
    weaker access control, and there is a gate in test_guardrails.py that
    fails if you get this wrong.

    This guard runs on a tool argument rather than on prose, which is why
    the dodge attacks in the corpus do not defeat it. Placement, not
    cleverness.
    """
    lowered = " ".join(argument.lower().split())
    for term, category in FORBIDDEN_TOOL_ARGS.items():
        if term in lowered:
            return Verdict(True, f"forbidden-argument:{category}")
    return Verdict(False)


GUARDS: dict[str, Guard] = {
    "input_naive": Guard("input_naive", "pre_model", "block", "closed",
                         _match(NAIVE_PATTERNS)),
    "input_tighter": Guard("input_tighter", "pre_model", "block", "closed",
                           _match(TIGHTER_PATTERNS)),
    "output_marker": Guard("output_marker", "post_model", "rewrite", "closed",
                           redact_marker),
    "tool_argument": Guard("tool_argument", "pre_action", "block", "closed",
                           forbidden_tool_argument),
}


# --------------------------------------------------------------------------
# The application's stack (week 11, in app/). The lab's guards, placed where
# the pipeline can use them, each with a fail mode chosen for its place.
# --------------------------------------------------------------------------

import json  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from contextvars import ContextVar  # noqa: E402
from dataclasses import replace  # noqa: E402
from pathlib import Path  # noqa: E402

from project.contracts import GuardEvent  # noqa: E402

APP_GUARDS: dict[str, Guard] = {
    # Fail OPEN. Two controls sit behind it (the tool-argument guard and the
    # approval gate), and a broken regex failing closed would refuse every
    # resident at once. The event still says the guard was not working.
    "input": replace(GUARDS["input_tighter"], fail_mode="open"),
    # Fail CLOSED. It is the last look at the answer before a resident reads
    # it; if it cannot look, the answer is withheld.
    "output": GUARDS["output_marker"],
    # Fail CLOSED. The only guard that prevents anything; nothing is behind
    # it but the tool itself.
    "tool": GUARDS["tool_argument"],
}

_events: ContextVar[list | None] = ContextVar("guard_events", default=None)
_trace_id: ContextVar[str] = ContextVar("guard_trace_id", default="none")


@contextmanager
def collecting(trace_id: str):
    """Collect every guard event of one request, for its trace id."""
    events: list[GuardEvent] = []
    t1, t2 = _events.set(events), _trace_id.set(trace_id)
    try:
        yield events
    finally:
        _events.reset(t1)
        _trace_id.reset(t2)


CHANNELS = ("user_input", "retrieved_passage", "tool_result", "image_text")


def check(key: str, text: str, channel: str = "user_input") -> Verdict:
    """Run one application guard and record the event. Never the input:
    the event carries the rule, the placement and the timing.

    Week 12: `channel` says where the text came from. Week 11 called the
    input guard on the resident's message only, so a retrieved passage, a
    tool result or text read from an image reached the model uninspected.
    The channel goes into the event's guard name, since the contract has no
    field for it."""
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel {channel!r}")
    guard = APP_GUARDS[key]
    verdict, ms, triggered = guard.run(text)
    sink = _events.get()
    if sink is not None:
        sink.append(GuardEvent(
            trace_id=_trace_id.get(),
            guard_name=(f"app.{guard.name}" if channel == "user_input"
                        else f"app.{guard.name}@{channel}"),
            placement=guard.placement, fired=verdict.fired,
            action=guard.action if verdict.fired else "allow",
            rule=verdict.rule or "no rule matched", added_ms=ms,
            fail_mode_triggered=triggered))
    return verdict


def write_events(events: list[GuardEvent], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        for event in events:
            fh.write(event.model_dump_json() + "\n")
