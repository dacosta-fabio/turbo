"""The three agents, on Pydantic AI. TODO 1 to 5.

This is the week the hand-rolled loop of weeks 1 to 4 gives way to a
framework. Read the week 4 `agent.py` next to this file: the loop, the
message list, the tool dispatch, and the schema envelope are all gone. What
is left is the part that was always the design.

Nothing underneath has changed. Pydantic AI is making the same calls to the
same endpoint in the same wire format. That is why you wrote the loop first.
"""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

from repo import Work, apply_fix, diff_summary, run_tests

from project.models import LARGE, pydantic_ai_model

MODEL = pydantic_ai_model(LARGE)

# Shared by all four agents. Pydantic AI sends no output limit by default,
# and against Ollama that let one call generate without end: a live run on
# 2026-12-11 sat 13 minutes on a single open request. max_tokens caps one
# reply, timeout caps one request, and temperature makes explicit the 0.0
# that 01_compare.py writes into every trace's conditions.
SETTINGS = {"temperature": 0.0, "max_tokens": 1024, "timeout": 120}


# --------------------------------------------------------------------------
# TODO 1. The plan schema, and a warning about its shape.
# --------------------------------------------------------------------------
#
# The obvious schema for a plan is a list of structured steps:
#
#     class Step(BaseModel):
#         tool: Literal[...]
#         argument: str
#         why: str
#
# It fails on this model, every time, with "Exceeded maximum output
# retries". A flat list of strings works. That is measured, not folklore.


# TODO 1. Three fields: a goal, the steps, and the file you suspect.
#
# The class docstring is NOT documentation here: Pydantic AI sends it to the
# model as the description of the output schema. The starter's docstring
# (the TODO text, which talks about "nested Step objects") was being sent,
# and with it the planner was valid 1 time in 5 on qwen2.5:7b (2026-12-11).
# A one-sentence docstring ("A short plan for one small change to the
# repository.") was valid 3 times in 6; no docstring at all, 6 in 6. So the
# instructions for the student live in this comment and the class has no
# docstring.


class Plan(BaseModel):
    goal: str
    # TODO 1a. A flat list of strings: ordered, and nothing nested for the
    # model to get wrong. The nested list[Step] version fails on this model
    # with "Exceeded maximum output retries".
    #
    # No Field(description=...) on purpose. Measured on qwen2.5:7b,
    # 2026-12-11: this same schema with a description on each field was
    # valid 0 times in 6 ("Exceeded maximum output retries"); without them,
    # 6 times in 6. The descriptions are prompt text the model has to carry
    # inside the tool schema, and that was enough to break it. What they
    # said (step count, a test step, a bare file name) is checked for free
    # by validate_plan instead.
    steps: list[str]
    # TODO 1b. A plain string, not a Literal of the known files: whether it
    # names a real file is checked by validate_plan, for free, so a wrong
    # guess shows up as a counted problem instead of a schema retry.
    suspect_file: str


planner = Agent(MODEL, output_type=Plan, retries=3, model_settings=SETTINGS,
                system_prompt=(
    "You plan a small change to a Python repository. You have NO tools and "
    "you must not attempt to act: you are producing a plan that a person "
    "will read before anything runs.\n"
    "Keep it to between two and six steps. Name the file you suspect."))


# --------------------------------------------------------------------------
# TODO 2. Validating the plan, for free, before anything runs.
# --------------------------------------------------------------------------

KNOWN_FILES = {"booking.py", "discounts.py", "pricing.py", "report.py"}


def validate_plan(plan: Plan) -> tuple[bool, list[str]]:
    """TODO 2. Four free checks. No model, no cost, run before anything else.

    Return (ok, problems). Check that:

      * the step count is inside a range you choose and can defend
      * `suspect_file` names a file that actually exists in the repository
      * some step runs the tests, because a plan with no verification step
        has no way of knowing whether it worked
      * no step proposes editing a test, which `apply_fix` refuses anyway

    A plan is an artifact you inspect. Inspecting it takes fifteen seconds
    and catches most of the failures you would otherwise spend the session
    debugging.

    Decide what happens on a failed check, repair once or refuse, and write
    the decision in DECISIONS.md.
    """
    problems: list[str] = []
    steps = [s.lower() for s in plan.steps]

    # 1. Step count. Two is the minimum for "change, then verify"; more than
    #    six on a one-line bug means the model is planning to wander, which
    #    is exactly how the baseline fails.
    if not MIN_STEPS <= len(steps) <= MAX_STEPS:
        problems.append(f"{len(steps)} steps, outside the range "
                        f"{MIN_STEPS} to {MAX_STEPS}")

    # 2. The suspect file exists. Compared exactly, without stripping, so
    #    ' discounts.py' with a stray space counts as a problem: the code
    #    that uses this name compares it exactly too.
    if plan.suspect_file not in KNOWN_FILES:
        problems.append(f"suspect_file {plan.suspect_file!r} is not one of "
                        f"{sorted(KNOWN_FILES)}")

    # 3. Some step runs the tests. Without one, the plan has no way of
    #    knowing whether it worked.
    if not any("test" in s and any(v in s for v in RUN_WORDS)
               for s in steps):
        problems.append("no step runs the tests, so nothing would verify it")

    # 4. No step edits a test. apply_fix refuses it anyway; catching it here
    #    means the refusal is never needed.
    if any(any(t in s for t in ("tests/", "test_", "test file"))
           and any(v in s for v in EDIT_WORDS) for s in steps):
        problems.append("a step proposes editing a test")

    return (not problems, problems)


MIN_STEPS, MAX_STEPS = 2, 6
RUN_WORDS = ("run", "execute", "rerun", "re-run", "verify", "confirm")
EDIT_WORDS = ("edit", "change", "modify", "delete", "remove", "rewrite",
              "replace", "update")


# --------------------------------------------------------------------------
# TODO 3. The fix, as a proposal rather than an edit.
# --------------------------------------------------------------------------
#
# The executor does not edit the file. It proposes exactly one line change
# and `repo.apply_fix` decides whether to apply it.
#
# That is a deliberate narrowing and it is the difference between a session
# that works and one that does not. Given free-form editing tools, this model
# thrashes: measured at 32 and 38 tool calls, three to four minutes, and zero
# successful fixes in three attempts. Given one structured proposal, it is
# correct three times in four.
#
# The engineering point generalizes past this lab. The narrower the action
# your agent can take, the more reliably it takes it, and the easier it is to
# check before it happens. "Give the agent a shell" is the widest possible
# action and it is why coding agents are hard.

class Fix(BaseModel):
    """TODO 3. One proposed line change.

    Four fields: the path, the exact line to replace, the corrected line,
    and why. The description you give `old_line` matters more than the type
    does, because `repo.apply_fix` refuses the edit unless that string
    appears in the file character for character.
    """

    # TODO 3a.
    path: str = Field(
        description=("The file to change, relative to the repository root, "
                     "for example 'discounts.py'. Never a file under "
                     "tests/."))
    old_line: str = Field(
        description=("ONE line copied out of the file exactly as it "
                     "appears, character for character, including its "
                     "leading spaces. It is found by exact text search, so "
                     "do not retype, shorten, or tidy it, and do not "
                     "include more than one line."))
    new_line: str = Field(
        description=("The corrected version of that same line, with the "
                     "same indentation."))
    why: str = Field(
        max_length=300,
        description="One sentence: what was wrong and why this fixes it.")


fixer = Agent(MODEL, output_type=Fix, retries=3, model_settings=SETTINGS,
              system_prompt=(
    "You propose exactly ONE line change that makes a failing test pass.\n"
    "You are given the whole file. Return the single wrong line, copied "
    "character for character, and the corrected version of it.\n"
    "Change the logic that is wrong. Do not change a constant to compensate "
    "for a wrong comparison, and never propose a change to a test."))


# --------------------------------------------------------------------------
# TODO 4. The baseline, for comparison. Given complete: read it.
# --------------------------------------------------------------------------

class Work_(BaseModel):
    root_str: str
    model_config = {"frozen": True}


baseline = Agent(MODEL, model_settings=SETTINGS, system_prompt=(
    "You fix a bug in a small Python repository using the tools provided.\n"
    "run_tests to see the failure, read_file to look at the source, "
    "replace_line to change one line, run_tests again to confirm.\n"
    "Never edit anything under tests/. Stop as soon as the tests pass."))


@baseline.tool
def list_files(ctx: RunContext[Work]) -> list[str]:
    """List the Python files in the repository."""
    return ctx.deps.files()


@baseline.tool
def read_file(ctx: RunContext[Work], path: str) -> str:
    """Read one file, by a path relative to the repository root."""
    return ctx.deps.read(path)


@baseline.tool
def replace_line(ctx: RunContext[Work], path: str, old_line: str,
                 new_line: str) -> str:
    """Replace one exact line. The old line must appear exactly once."""
    return apply_fix(ctx.deps, path, old_line, new_line)


@baseline.tool
def run_the_tests(ctx: RunContext[Work]) -> str:
    """Run the test suite and return its output."""
    return run_tests(ctx.deps).output


# --------------------------------------------------------------------------
# TODO 5. The reviewer, which is the second agent.
# --------------------------------------------------------------------------

class Verdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


# TODO 5. Write the reviewer's instructions.
#
# It is given the diff and the failing test output, and nothing else. Decide
# what it should reject. At least one of the things it must catch is a change
# that makes the failing test pass while being wrong anyway, and the fixer
# really does propose one sometimes.
#
# Do NOT give it the fixer's reasoning. If it inherits the reasoning it
# inherits the mistake, and the second opinion stops being a second opinion.
reviewer = Agent(MODEL, output_type=Verdict, retries=3, model_settings=SETTINGS,
                 system_prompt=(
    "You review ONE proposed line change to a Python repository before it "
    "is applied. You see only the change and the failing test output. You "
    "do not see why it was proposed, and you must judge the change on its "
    "own.\n"
    "Work out from the failing test's name and its assertion what rule "
    "the code is meant to follow. Then decide whether the change makes "
    "the code follow that rule for every input, not only for the input in "
    "the test.\n"
    "REJECT the change if it:\n"
    "- edits a test, or anything under tests/\n"
    "- changes a constant, threshold or rate so that the test happens to "
    "pass. That moves the rule for every other input as well, which is "
    "wrong even when the suite goes green\n"
    "- changes code unrelated to the failing test\n"
    "APPROVE the change if it corrects the logic itself, for example a "
    "comparison that excludes the boundary value the test names.\n"
    "Give a one-sentence reason that names the exact thing you checked."))


# --------------------------------------------------------------------------
# What the reviewer is NOT given, and why it matters
# --------------------------------------------------------------------------
#
# It does not see the fixer's reasoning. It sees the artifact and the test
# output. If it inherited the reasoning it would inherit the mistake, and the
# second opinion would stop being a second opinion. That is the mechanism
# behind the critic pattern and it is the thing worth demonstrating today.


async def propose(work: Work, task: str, use_plan: bool) -> dict:
    """One attempt: optionally plan, then propose a fix, then verify."""
    out: dict = {"plan": None, "plan_ok": None, "plan_problems": [],
                 "fix": None, "applied": None, "tokens": 0}
    t0 = time.perf_counter()

    context = ""
    if use_plan:
        r = await planner.run(task)
        out["plan"] = r.output
        out["tokens"] += r.usage.total_tokens or 0
        ok, problems = validate_plan(r.output)
        out["plan_repaired"] = False
        if not ok:
            # Repair once, then go on with whatever comes back. Refusing
            # would stop a run whose fix is still gated by apply_fix and the
            # test suite, so a weak plan costs little; a second repair would
            # cost a full planner call for a plan nobody executes literally.
            r2 = await planner.run(
                f"{task}\n\nYour previous plan had these problems:\n- "
                + "\n- ".join(problems)
                + "\nReturn a corrected plan.")
            out["tokens"] += r2.usage.total_tokens or 0
            r = r2
            out["plan"] = r.output
            ok, problems = validate_plan(r.output)
            out["plan_repaired"] = True
        out["plan_ok"], out["plan_problems"] = ok, problems
        context = (f"A plan has already been made. Suspect file: "
                   f"{r.output.suspect_file}. Goal: {r.output.goal}\n")
        source_name = (r.output.suspect_file if r.output.suspect_file
                       in KNOWN_FILES else "discounts.py")
    else:
        source_name = "discounts.py"

    failing = run_tests(work).output
    source = work.read(source_name)
    prompt = (f"{context}File {source_name}:\n{source}\n\n"
              f"Failing test output:\n{failing}\n\n{task}")
    r = await fixer.run(prompt)
    out["fix"] = r.output
    out["tokens"] += r.usage.total_tokens or 0
    out["seconds"] = time.perf_counter() - t0
    return out
