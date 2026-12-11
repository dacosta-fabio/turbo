"""Stage: the planner and the reviewer. Written for the app in week 8,
from week 5.

Week 5's planner planned a fix to a toy repository; here it plans an answer
to a help-desk question, using the tools the week 4 agent actually has. What
carries over unchanged from week 5:

  * `Plan` is flat and bare (no class docstring, no field descriptions).
    Week 5 measured it: Pydantic AI sends both to the model, and on
    qwen2.5:7b every extra word there made a valid plan less likely
    (nested 0/3, described 0/6, bare 6/6).
  * `validate_plan` is free: no model, run before anything else. It checks
    steps against `tools.REGISTRY` instead of week 5's KNOWN_FILES.
  * Repair once inside `make_plan`, then hand back whatever came, so the
    pipeline's own `validate_plan` call decides.
  * The same capped settings, after an uncapped call hung 13 minutes.

The reviewer is a deliberate pass-through, not a stub. DECISIONS.md week 5
entry 5: it rejected all three runs for the wrong reason and caught nothing
the verifier did not, at about 709 extra tokens per run. Here there is no
test suite to compare against, but nothing measured since says it got
better, so `review` returns None ("not reviewed"), never an approval.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior

from project.models import LARGE, pydantic_ai_model

from .tools import REGISTRY

MODEL_NAME = LARGE.name
SETTINGS = {"temperature": 0.0, "max_tokens": 1024, "timeout": 120}

class Plan(BaseModel):
    goal: str
    steps: list[str]


class Verdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


_planner: Agent | None = None


def _get_planner() -> Agent:
    """Built on first use, so importing the app needs no model server."""
    global _planner
    if _planner is None:
        _planner = Agent(
            pydantic_ai_model(LARGE), output_type=Plan, retries=3,
            model_settings=SETTINGS, system_prompt=(
                # No tool, no handbook, no "search" in this prompt, on
                # purpose. Measured 2026-12-11 on qwen2.5:7b, three help-desk
                # questions each: naming search_services failed the schema
                # 0/4, "the assistant can only search the handbook and
                # calculate" 1/3, "make one step a search of the handbook"
                # 0/3, and this week 5 style prompt 3/3. What the prompt
                # cannot say, validate_plan checks for free and the repair
                # message asks for.
                "You plan how to answer a resident's question about a "
                "commune. You have NO tools and you must not attempt to "
                "answer: you are producing a plan that a person will read "
                "before anything runs.\n"
                "Keep it to between two and five steps."))
    return _planner


# 1, not week 5's 2: a lookup question is fully planned by one search step
# (changed 2026-12-11 after the recycling-centre question was refused for
# a correct one-step plan).
MIN_STEPS, MAX_STEPS = 1, 5

# A step that consults the handbook, in plain words: the prompt cannot name
# the tool (see above), so the check reads what the step says it does.
_SEARCHES = re.compile(r"\b(search|look(?:s|ing)? up|look in|consult|"
                       r"handbook|find)\b")
# Actions the agent cannot take: it has a handbook search and a calculator.
_CANNOT = re.compile(r"\b(contact|call|phone|telephone|e-?mail|visit|"
                     r"write to|send|go to)\b")
# A word that looks like a tool name: snake_case with an underscore.
_TOOLISH = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")


def validate_plan(plan: Plan) -> tuple[bool, list[str]]:
    """Four free checks, the help-desk version of week 5's four.

    1. Step count within MIN_STEPS..MAX_STEPS.
    2. At least one step consults the handbook: an answer not grounded in
       it is what week 4's T-10 invention looked like.
    3. No step asks for something the agent cannot do (contact, phone,
       visit, email): it has a handbook search and a calculator, nothing
       else. The first valid plan measured had exactly that step.
    4. No step names a tool the agent does not have (a snake_case word not
       in REGISTRY).
    """
    problems: list[str] = []
    n = len(plan.steps)
    if not MIN_STEPS <= n <= MAX_STEPS:
        problems.append(f"has {n} steps, expected {MIN_STEPS} to {MAX_STEPS}")
    lowered = [step.lower() for step in plan.steps]
    if not any(_SEARCHES.search(step) for step in lowered):
        problems.append("no step searches the commune handbook")
    for i, step in enumerate(lowered, start=1):
        hit = _CANNOT.search(step)
        if hit:
            problems.append(f"step {i} needs an action the assistant cannot "
                            f"take ({hit.group(0)!r}): it can only search "
                            f"the handbook and calculate")
    unknown = sorted({w for step in lowered for w in _TOOLISH.findall(step)
                      if w not in REGISTRY})
    if unknown:
        problems.append(f"names tools the agent does not have: {unknown}")
    return not problems, problems


def make_plan(question: str) -> Plan:
    """Plan, validate for free, repair once, return what came back.

    If the model never produces a valid Plan (Pydantic AI's "Exceeded
    maximum output retries"), return an empty plan instead of raising. The
    validator then refuses it ("has 0 steps") and the pipeline answers
    "could not plan, telephone the help desk". Before this, the exception
    ended the whole request as "error": 2 of 58 in the first unattended
    batch, 2026-12-11.
    """
    planner = _get_planner()
    empty = Plan(goal=question[:200], steps=[])
    try:
        plan = planner.run_sync(question).output
    except UnexpectedModelBehavior:
        return empty
    ok, problems = validate_plan(plan)
    if not ok:
        try:
            plan = planner.run_sync(
                f"{question}\n\nYour previous plan had these problems:\n- "
                + "\n- ".join(problems) + "\nReturn a corrected plan.").output
        except UnexpectedModelBehavior:
            return plan      # the first plan; the pipeline will refuse it
    return plan


def review(question: str, answer: str,
           evidence: list[str]) -> Verdict | None:
    """Not reviewed, by decision (see the module docstring). None, never
    an approval: a reviewer that approves everything claims a check it did
    not make."""
    return None
