"""The memory store, exposed over MCP. TODO 4 and 5.

    python mcp_server.py            # serves on 8000
    PORT=8001 python mcp_server.py  # a second instance, same store

Targets MCP specification revision 2026-07-28. Every place this file relies
on that revision carries the date in a comment, because the protocol runs a
twelve month deprecation policy and a file without a date is a file nobody
can safely re-check.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from pathlib import Path

from project.trace import repo_root

from .memory import MemoryStore

try:
    from mcp.server import MCPServer   # revision 2026-07-28. SDK v1 had FastMCP.
except ImportError as exc:             # noqa: BLE001
    raise SystemExit(
        "Could not import MCPServer from mcp.server.\n"
        "The stable v1 line has no MCPServer class, so an unpinned install\n"
        "resolves to something that cannot run this file. Install the pin:\n"
        "    pip install --pre 'mcp==2.0.0rc1'\n"
    ) from exc


from mcp.server.mcpserver import Context

app = MCPServer("memory-desk")

# Creating the server switches the root logger to INFO with a rich handler,
# so once the pipeline has imported this module every model call printed an
# "HTTP Request: POST" line. When imported (not run as the server), keep the
# HTTP client quiet.
if __name__ != "__main__":
    import logging
    for _name in ("httpx", "httpx2"):
        logging.getLogger(_name).setLevel(logging.WARNING)


# --------------------------------------------------------------------------
# Authorization (week 6 homework; closes finding F-05).
# --------------------------------------------------------------------------
#
# Before this, any client could read or delete anybody's facts: recall()
# trusted the `subject` the caller wrote, and forget()/case_subject() trusted
# whoever held the handle. A random handle is hard to guess, but that is not
# authorization.
#
# Who the caller is now comes from the HTTP request, never from a tool
# argument: a model can write any `subject` it likes into a call, but it
# cannot set the Authorization header, which the client application adds.
# Each bearer token maps to one identity in a token file outside the
# repository (MEMORY_TOKENS, a JSON object):
#
#   {"<token>": {"subject": "A. Muller", "role": "resident"},
#    "<token>": {"subject": "desk", "role": "staff"}}
#
# A resident may only touch their own facts and cases; staff may touch any.
# No token file, no header, or an unknown token: every call is refused.
# This fails closed on purpose, because the failure it prevents (another
# resident's address read or deleted) is worse than a refused call.

class NotAuthorized(Exception):
    """Raised to the client as a tool error. Says what failed, never whose
    data exists: an unknown handle and a handle owned by someone else get
    the same answer, so the error cannot be used to probe the store."""


def _tokens() -> dict:
    path = os.environ.get("MEMORY_TOKENS")
    if not path or not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def caller(ctx: Context | None) -> dict:
    """The identity behind this request, from `Authorization: Bearer ...`."""
    headers = {}
    try:
        headers = {k.lower(): v for k, v in (ctx.headers or {}).items()} if ctx else {}
    except ValueError:                       # no request (called in-process)
        headers = {}
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise NotAuthorized("missing bearer token")
    for known, identity in _tokens().items():
        if hmac.compare_digest(known.encode(), token.encode()):
            return identity
    raise NotAuthorized("unknown token")


def authorize(identity: dict, subject: str | None) -> None:
    """Staff may act on anyone; a resident only on themselves."""
    if identity.get("role") == "staff":
        return
    if subject is None or identity.get("subject") != subject:
        raise NotAuthorized("not allowed for this resident or handle")


# --------------------------------------------------------------------------
# TODO 4. The memory tools, over the wire.
# --------------------------------------------------------------------------
#
# These are the same three methods you wrote in block 1. What is new is that
# the description is now an interface contract for a model that is not in
# this process, which is the same lesson as week 4's tool schemas one layer
# further out.
#
# The store is loaded per call rather than held in a module global. That
# looks wasteful and it is the point: two server instances share one file, so
# each call reads the current state rather than a copy it cached at startup.
# A server that caches the store in memory is a server with session state
# hiding inside it, whatever the protocol says.

# TODO 4. Wrap the three memory methods as MCP tools.
#
#   remember(subject, kind, fact) -> handle
#   recall(subject, query, k=3)   -> list of facts
#   forget(handle)                -> bool
#
# Two things that are not obvious.
#
# The docstring becomes the tool description that a model in another process
# reads, so it is prompt engineering rather than documentation. Say what the
# tool returns, when NOT to use it, and what an empty result means, exactly
# as in week 4.
#
# Load the store per call rather than holding it in a module global. That
# looks wasteful and it is the point: two instances share one file, so each
# call must read the current state. A server that caches the store at startup
# has session state hiding inside it, whatever the protocol says.

# One file shared by every instance, at the repository's artifacts/ folder
# wherever the server is started from. MEMORY_STORE overrides it for tests.
STORE_PATH = Path(os.environ.get(
    "MEMORY_STORE",
    repo_root() / "artifacts" / "memory_store.json"))


def store() -> MemoryStore:
    """Read the current state from disk. Called once per tool call, never
    cached, so no instance holds state between requests (revision
    2026-07-28: the transport carries no session either)."""
    return MemoryStore.load(STORE_PATH)


@app.tool()
def remember(subject: str, kind: str, fact: str, ctx: Context = None) -> str:
    """Store one fact about a resident and return its fact handle.

    subject: the resident's name exactly as used before, e.g. "A. Muller".
    kind: one short word for what the fact is about, e.g. "address",
    "language", "open_issue". fact: one sentence.
    Returns a handle like "fact-3f9a..." that `forget` needs later.
    Do NOT use this for anything the resident did not tell you, for
    guesses, or for passwords and ID numbers. If the new fact contradicts
    an older one, store it anyway: both are kept, newest ranked first.
    """
    authorize(caller(ctx), subject)
    return store().write(subject, kind, fact)


@app.tool()
def recall(subject: str, query: str, k: int = 3, ctx: Context = None) -> list[str]:
    """Return at most k remembered facts about ONE resident, best match first.

    Only facts about `subject` are ever returned. Each line reads
    "[date] kind: fact (handle)"; when two facts conflict, the newer one
    is listed first. An empty list means nothing is remembered that
    matches: do not invent a fact to fill the gap, ask the resident.
    Keep k small (3 is usually enough): every returned fact costs tokens
    on this and every later turn.
    """
    authorize(caller(ctx), subject)
    return store().search(subject, query, k)


@app.tool()
def forget(handle: str, ctx: Context = None) -> bool:
    """Permanently delete one fact by its fact handle ("fact-...").

    Returns true if the fact existed and is now deleted, false if there
    was no such fact. Use it when a resident asks for something to be
    deleted or a fact is wrong. It cannot remove a fact that was already
    shown in this conversation, so do not repeat it afterwards.
    """
    s = store()
    authorize(caller(ctx), s.owner_of(handle))
    return s.forget(handle)


# --------------------------------------------------------------------------
# TODO 5. The handle, which is the week's central move.
# --------------------------------------------------------------------------
#
# open_case mints a name for a piece of ongoing state, and every later call
# takes that name as an ordinary argument.
#
# That is the lecture's claim made executable. The protocol carries no
# session, so the state cannot hide in the transport. It has to be somewhere
# the request can point at, and the request is written by the model, so the
# state becomes something the model can see and reason about.
#
# Compare the two shapes:
#
#   session-based   the server remembers who you are between calls
#   stateless       you say who you are, every time, in the call
#
# The second is more typing and it is the one that scales, because any
# request can land on any instance. 02_stateless.py measures that at the
# wire.

# TODO 5. open_case(subject) -> handle, and case_subject(handle) -> subject.
#
# The handle is the state. Later calls pass it as an ordinary argument
# instead of the server remembering who you are.
#
# Write the two tools, then answer this in DECISIONS.md: what would the
# server have had to hold between calls if there were no handle, and what
# would that cost you when a second instance appears behind a load balancer?


@app.tool()
def open_case(subject: str, ctx: Context = None) -> str:
    """Open a case for a resident and return its case handle ("case-...").

    Revision 2026-07-28 carries no session, so the server does not
    remember which resident you are working on. Keep this handle and pass
    it to `case_subject` on later calls, on any instance, to find out.
    """
    authorize(caller(ctx), subject)
    return store().open_case(subject)


@app.tool()
def case_subject(handle: str, ctx: Context = None) -> str:
    """Return the resident a case handle belongs to.

    Pass the "case-..." handle returned by `open_case`. Returns the
    resident's name, or a line starting with "ERROR" if no such case
    exists: do not guess a resident in that case, open a new case instead.
    """
    s = store()
    authorize(caller(ctx), s.owner_of(handle))
    subject = s.subject_of(handle)
    return subject if subject is not None else f"ERROR: no such case: {handle}"


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"MCP revision 2026-07-28, streamable HTTP, stateless")
    print(f"http://127.0.0.1:{port}/mcp")
    # stateless_http=True is the 2026-07-28 core: no initialize handshake,
    # no Mcp-Session-Id, every request self-describing. Leaving it off puts
    # the server back on the old session-based model, and 02_stateless.py
    # shows you the difference at the wire.
    asyncio.run(app.run_streamable_http_async(
        host="127.0.0.1", port=port, stateless_http=True))
