"""The retry ladder. TODO 1 and 2.

Four responses to a failing step, and the lecture's instruction is to choose
one per step IN ADVANCE, by consequence, and to record which one fired:

    retry     the same call again, because the failure looks transient
    fallback  a different, worse call that is more likely to work
    degrade   answer partially, and say what is missing
    escalate  stop and ask a human

The policy is data, not control flow. That is what lets the same pipeline
run with one attempt in a fast test and three in the lab, and it is what
makes the policy reviewable. A try and except at every call site is the
thing this replaces, and finding fourteen of them later is the reason.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

from .faults import ContractDrift, RateLimited, ServerError, ToolTimeout


@dataclass
class StepPolicy:
    attempts: int = 3
    base_delay: float = 0.05
    jitter: bool = True
    max_elapsed: float = 5.0
    on_exhausted: str = "degrade"       # or "escalate"


@dataclass
class Attempt:
    n: int
    error: str | None
    slept: float = 0.0


@dataclass
class StepResult:
    value: object = None
    ok: bool = False
    attempts: list[Attempt] = field(default_factory=list)
    used_fallback: bool = False
    outcome: str = "ok"                 # ok | fallback | degraded | escalated

    @property
    def tries(self) -> int:
        return len(self.attempts)


# --------------------------------------------------------------------------
# TODO 1. Which errors deserve a second call?
# --------------------------------------------------------------------------

def is_retryable(exc: BaseException) -> bool:
    """TODO 1. Draw a line you can defend.

    Three of the exceptions in faults.py say "the upstream is having a
    moment", and a moment is exactly what a retry buys. One of them does
    not, and putting it on the wrong side of this line is the mistake this
    session exists to catch: the call SUCCEEDED, the response was valid, and
    a field had been renamed. Retrying that produces the same valid, wrong
    response as fast as the network allows, and then reports a timeout that
    never happened.

    Record in DECISIONS.md which one you excluded and why. Then consider a
    401, which is not in this lab: retrying an authentication failure turns
    a broken credential into a slow broken credential, and on some upstreams
    into a locked account.
    """
    # Retryable: the three that say "the upstream is having a moment". A
    # timeout, a 429 (after a wait, which the backoff provides) and a 500.
    # Excluded on purpose: ContractDrift. The call succeeded and the
    # response is valid and wrong; a retry returns the same renamed field
    # as fast as the network allows. Everything else (a ValueError from a
    # bad argument, a KeyError in our own code, a 401 if we had one) is a
    # bug or a broken credential, and a retry only makes it slower.
    if isinstance(exc, (ToolTimeout, RateLimited, ServerError)):
        return True
    # In the application the agent step calls a real model, so its
    # transient failures arrive as the OpenAI client's exceptions, not the
    # lab's. Same line, same reasons: a timeout, a dropped connection, a
    # 429 and a 5xx are retryable. Matched by name so this module does not
    # need the openai package. Deliberately absent: AuthenticationError
    # (401), PermissionDeniedError, BadRequestError, NotFoundError.
    return type(exc).__name__ in {"APITimeoutError", "APIConnectionError",
                                  "RateLimitError", "InternalServerError"}


# --------------------------------------------------------------------------
# TODO 2. Backoff with jitter, capped twice.
# --------------------------------------------------------------------------

def call_with_policy(fn, *args, policy: StepPolicy, fallback=None,
                     validate=None, **kwargs) -> StepResult:
    """TODO 2. Call `fn`, retrying by policy, then falling back, then degrading.

    Fill in a StepResult as you go: every attempt with its error, whether
    the fallback was used, and the final outcome. You report those counts at
    the checkpoint, and "it retried a few times" is not a count.

    Four things to get right.

    Two caps, not one. `attempts` bounds how many times you try and
    `max_elapsed` bounds how long the whole ladder may take. Without the
    second, three attempts with exponential backoff can still block a user
    for a minute.

    Exponential backoff: the delay doubles each time.

    Jitter, and it is not decoration. Ask what happens when thirty laptops
    in a room retry a rate limited endpoint at exactly the same interval.
    They re-collide, in lockstep, every time.

    `validate` runs on SUCCESS and is how contract drift is caught. It
    raises ContractDrift, which your `is_retryable` should refuse, so the
    ladder skips past retrying straight to the fallback. If you find
    yourself retrying a drifted response, TODO 1 is wrong.
    """
    result = StepResult()
    started = time.monotonic()
    slept = 0.0

    # 1. Retry: up to `attempts` calls of the primary, inside `max_elapsed`.
    for n in range(1, max(policy.attempts, 1) + 1):
        try:
            value = fn(*args, **kwargs)
            if validate is not None:
                validate(value)          # raises ContractDrift on a bad shape
        except Exception as exc:         # noqa: BLE001 - recorded, not hidden
            result.attempts.append(
                Attempt(n, f"{type(exc).__name__}: {exc}", slept))
            if not is_retryable(exc) or n >= policy.attempts:
                break                    # drift and bugs skip straight on
            # Exponential backoff: base, 2x base, 4x base ...
            delay = policy.base_delay * (2 ** (n - 1))
            if policy.jitter:
                # Full jitter: anywhere in [0, delay]. Thirty clients that
                # all failed at the same moment no longer retry in lockstep.
                delay = random.uniform(0.0, delay)
            # The second cap: never start a sleep that would overrun the
            # whole ladder's time budget.
            if time.monotonic() - started + delay > policy.max_elapsed:
                break
            time.sleep(delay)
            slept = delay
            continue
        result.attempts.append(Attempt(n, None, slept))
        result.value, result.ok, result.outcome = value, True, "ok"
        return result

    # 2. Fallback: a different, worse call that is more likely to work.
    #    Validated too: a fallback that returns a drifted shape is no better.
    if fallback is not None:
        n = len(result.attempts) + 1
        try:
            value = fallback(*args, **kwargs)
            if validate is not None:
                validate(value)
        except Exception as exc:         # noqa: BLE001
            result.attempts.append(
                Attempt(n, f"fallback {type(exc).__name__}: {exc}", 0.0))
        else:
            result.attempts.append(Attempt(n, None, 0.0))
            result.value, result.ok = value, True
            result.used_fallback, result.outcome = True, "fallback"
            return result

    # 3. Exhausted: degrade (answer partially, say what is missing) or
    #    escalate (stop and ask a human), as the step's policy chose.
    result.value, result.ok = None, False
    result.outcome = ("escalated" if policy.on_exhausted == "escalate"
                      else "degraded")
    return result
