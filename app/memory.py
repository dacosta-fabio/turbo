"""The memory store, and the handle. TODO 1 to 3.

Two things live here and they are easy to confuse.

**Memory** is what the agent remembers about a resident across runs: facts,
written once and searched later. It is a store.

**A handle** is a name for a piece of state that the agent carries in its own
messages. It is not memory, it is an address. `open_case` mints one, and
every later call passes it back as an ordinary argument.

The distinction is the whole week. Block 2 shows why: when the protocol stops
carrying state for you, the state does not vanish, it becomes an argument
with a name the model can see.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PATH = Path("artifacts/memory_store.json")

# How long a fact lives. 90 days: long enough for a help-desk case to be
# opened, chased and closed, short enough that the store is not a
# permanent file on every resident who ever wrote in.
RETENTION_DAYS = 90

_STOPWORDS = {"the", "and", "for", "with", "that", "this", "what", "does",
              "about", "from", "have", "has", "was", "are", "is", "a", "an",
              "to", "of", "in", "on", "at", "my", "me", "i", "you", "it"}


def _words(text: str) -> set[str]:
    """Lower-cased words, punctuation stripped, stopwords dropped."""
    cleaned = "".join(c.lower() if c.isalnum() else " " for c in text)
    return {w for w in cleaned.split() if w not in _STOPWORDS and len(w) > 1}


# --------------------------------------------------------------------------
# Week 7: the corpus behind the same search
# --------------------------------------------------------------------------

_CORPUS_INDEX = None        # built on the first search of a process


def _search_corpus(query: str, k: int) -> list[str]:
    """Dense retrieval over the week 7 corpus, size 600, overlap 80.

    The index is built once per process (under a second with the embedding
    model loaded). If the embedding endpoint is down, fall back to week 7's
    keyword search over the same chunks rather than return nothing.
    """
    global _CORPUS_INDEX
    from .chunking import load_chunks
    from .retrieval import DenseIndex, keyword_search
    try:
        if _CORPUS_INDEX is None:
            _CORPUS_INDEX = DenseIndex(load_chunks(600, 80), name="app_s600")
        hits = _CORPUS_INDEX.search(query, k=k)
    except OSError:
        hits = keyword_search(load_chunks(600, 80), query, k=k)
    return [f"[{c.doc_id} :: {c.section}] {c.text.split(chr(10), 1)[-1]}"
            for c in hits]

def _embed(texts: list[str]) -> list[list[float]]:
    """One batched call to the local embedding endpoint (week 7, TODO 3a)."""
    import urllib.request
    from project.models import EMBED, OLLAMA_URL
    body = json.dumps({"model": EMBED.name, "input": texts}).encode("utf-8")
    req = urllib.request.Request(f"{OLLAMA_URL}/api/embed", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["embeddings"]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0



@dataclass
class Fact:
    subject: str
    kind: str
    text: str
    handle: str
    written_at: str


@dataclass
class MemoryStore:
    """A file-backed store. Deliberately not a database and not a vector store.

    Week 7 replaces `search` with real retrieval over embeddings. Keep the
    keyword version behind this one method and next week costs you ten lines
    instead of a refactor.
    """

    path: Path = DEFAULT_PATH
    facts: list[Fact] = field(default_factory=list)
    cases: dict[str, str] = field(default_factory=dict)

    # ----------------------------------------------------------------
    # TODO 1. Writing, and the handle it returns.
    # ----------------------------------------------------------------

    def write(self, subject: str, kind: str, text: str) -> str:
        """TODO 1. Append one fact and return a handle for it.

        Three decisions here, and all three go in DECISIONS.md with a reason.

        What does a handle look like? A sequential `fact-0007` tells anyone
        who sees it how many facts exist and lets them guess `fact-0006`,
        which is a read of somebody else's data. Week 12 attacks exactly
        this.

        What happens when a new fact contradicts an older one? Keeping both
        means `recall` can return two contradictory facts and something has
        to cope. Overwriting means losing what changed and when. Pick one.

        How long does a record live? Nothing here expires, which is a choice
        and the wrong one for a real service holding residents' data. If you
        keep it, say so rather than leaving it unsaid.
        """
        # Handle: 16 random hex characters (64 bits) from `secrets`, not a
        # counter. It says nothing about how many facts exist and cannot be
        # guessed from a neighbour. It is still a bearer token: whoever
        # holds it can forget the fact, which the homework's authorization
        # check has to close.
        handle = f"fact-{secrets.token_hex(8)}"

        # Conflict: keep both. The store is append-only per subject; search
        # returns each fact with its date and ranks newer first on a tie,
        # so "moved to rue X" after "lives at rue Y" shows what changed and
        # when, instead of silently losing the older fact.
        #
        # Retention: RETENTION_DAYS, after which a fact is purged on the
        # next write and never returned by search. Residents' data is kept
        # only as long as a case could plausibly still be open.
        self.purge_expired()
        self.facts.append(Fact(
            subject=subject, kind=kind, text=text, handle=handle,
            written_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
        self.save()
        return handle

    def _expired(self, fact: Fact) -> bool:
        written = time.mktime(time.strptime(fact.written_at,
                                            "%Y-%m-%dT%H:%M:%SZ"))
        return time.mktime(time.gmtime()) - written > RETENTION_DAYS * 86400

    def purge_expired(self) -> int:
        """Hard-delete every fact older than RETENTION_DAYS. Returns how many."""
        before = len(self.facts)
        self.facts = [f for f in self.facts if not self._expired(f)]
        return before - len(self.facts)

    # ----------------------------------------------------------------
    # TODO 2. Searching, and what k costs.
    # ----------------------------------------------------------------

    def search(self, subject: str, query: str, k: int = 3) -> list[str]:
        """Weeks 6 and 7 together, in the application. Same signature.

        The resident's own remembered facts come first, ranked densely
        (`_search_facts`, week 6 with week 7's embeddings), because a fact
        about this person (their language, their open case) is worth more
        to the answer than any handbook passage. The remaining slots, up to
        k, are filled from the week 7 corpus with the retriever and chunk
        size DECISIONS.md week 7 chose: dense, 600 characters, overlap 80.
        Each corpus line names its section, so the answer can cite it.
        """
        facts = self._search_facts(subject, query, k)
        room = max(k, 0) - len(facts)
        if room <= 0:
            return facts[:max(k, 0)]
        return facts + _search_corpus(query, room)

    def _search_facts(self, subject: str, query: str,
                      k: int = 3) -> list[str]:
        """TODO 2. Return at most k remembered facts about ONE subject.

        Scope to the subject BEFORE you score anything. That is not an
        optimization, it is the boundary that stops one resident's memory
        leaking into another's conversation, and it belongs here rather than
        in a sentence asking the model not to do it.

        Keyword overlap is fine. Week 7 replaces the body of this method
        with embeddings and the signature does not change, so keep the
        matching inside this one method.

        Then answer, at the checkpoint: what does k cost you in tokens per
        call, and what happens when the store holds four hundred facts?
        """
        # 1. The boundary, before any scoring: only this subject's live
        #    facts are ever looked at. Another resident's facts cannot come
        #    back however well they match.
        own = [f for f in self.facts
               if f.subject == subject and not self._expired(f)]

        # 2. Week 7: dense retrieval (nomic-embed-text, cosine), the
        #    retriever week 7's table chose. Only this part changed; the
        #    signature and the boundary above did not. A fact is one short
        #    sentence, so it is embedded whole: no chunking needed.
        if not own:
            return []
        try:
            vectors = _embed([query] + [f"{f.kind}: {f.text}" for f in own])
            q = vectors[0]
            scored = [(_cosine(q, v), i, f)
                      for i, (v, f) in enumerate(zip(vectors[1:], own))]
        except OSError:
            # Embedding endpoint down: fall back to week 6's keyword
            # overlap rather than recall nothing.
            words = _words(query)
            scored = [(len(words & _words(f"{f.kind} {f.text}")), i, f)
                      for i, f in enumerate(own)]
            if words:
                scored = [(s, i, f) for s, i, f in scored if s > 0]

        # 3. Best match first; on a tie the newer fact first (keep-both
        #    conflict policy). The list is in write order, so the position
        #    breaks ties between facts written in the same second. Then cut
        #    at k, because every returned fact is pasted into the model's
        #    context on every call.
        scored.sort(key=lambda sif: (sif[0], sif[1]), reverse=True)
        return [f"[{f.written_at[:10]}] {f.kind}: {f.text} ({f.handle})"
                for _, _, f in scored[:max(k, 0)]]

    # ----------------------------------------------------------------
    # TODO 3. Forgetting, which is not optional.
    # ----------------------------------------------------------------

    def forget(self, handle: str) -> bool:
        """TODO 3. Hard delete by handle. Return whether it existed.

        Not optional. A store that can only be written to is not a store you
        can operate, and "we keep everything forever" is an answer with a
        legal department attached to it.

        One line in DECISIONS.md about what this does NOT reach: anything
        already copied into a running conversation's messages. Deleting the
        fact does not un-say it.
        """
        # Hard delete: the fact is removed from the list and the file is
        # rewritten without it. Not reached: copies already pasted into a
        # running conversation, traces that logged a recall result, and any
        # backup of the JSON file.
        before = len(self.facts)
        self.facts = [f for f in self.facts if f.handle != handle]
        if len(self.facts) == before:
            return False
        self.save()
        return True

    # ----------------------------------------------------------------
    # The handle, which is block 2's subject
    # ----------------------------------------------------------------

    def open_case(self, subject: str) -> str:
        """Mint an explicit handle for a piece of ongoing state."""
        handle = f"case-{secrets.token_hex(6)}"
        self.cases[handle] = subject
        self.save()
        return handle

    def subject_of(self, handle: str) -> str | None:
        return self.cases.get(handle)

    def owner_of(self, handle: str) -> str | None:
        """The resident a fact or case handle belongs to, or None.
        Used by the MCP server's authorization check (week 6 homework)."""
        if handle in self.cases:
            return self.cases[handle]
        return next((f.subject for f in self.facts if f.handle == handle), None)

    # ----------------------------------------------------------------
    # Persistence
    # ----------------------------------------------------------------

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "facts": [vars(f) for f in self.facts],
            "cases": self.cases,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "MemoryStore":
        store = cls(path=path)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            store.facts = [Fact(**f) for f in data.get("facts", [])]
            store.cases = data.get("cases", {})
        return store
