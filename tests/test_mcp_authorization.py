"""F-05 regression: the MCP memory server checks WHO is calling.

Week 6 homework. The caller's identity comes from the bearer
token in the request headers, never from a tool argument, so a model that
writes another resident's name into `subject` gets nothing.
"""

import json

import pytest

pytest.importorskip("mcp.server")

from app import mcp_server as srv          # noqa: E402


class FakeCtx:
    def __init__(self, token=None):
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}


@pytest.fixture
def server(tmp_path, monkeypatch):
    tokens = {"tok-muller": {"subject": "A. Muller", "role": "resident"},
              "tok-weber": {"subject": "B. Weber", "role": "resident"},
              "tok-desk": {"subject": "desk", "role": "staff"}}
    (tmp_path / "tokens.json").write_text(json.dumps(tokens))
    monkeypatch.setattr(srv, "STORE_PATH", tmp_path / "store.json")
    monkeypatch.setenv("MEMORY_TOKENS", str(tmp_path / "tokens.json"))
    return srv


def test_resident_reads_own_facts(server):
    me = FakeCtx("tok-muller")
    server.remember("A. Muller", "address", "Lives at 3 Rue Haute.", ctx=me)
    assert any("Rue Haute" in f for f in
               server.recall("A. Muller", "address", ctx=me))


def test_resident_cannot_read_another_residents_facts(server):
    server.remember("A. Muller", "address", "Lives at 3 Rue Haute.",
                    ctx=FakeCtx("tok-muller"))
    with pytest.raises(server.NotAuthorized):
        server.recall("A. Muller", "address", ctx=FakeCtx("tok-weber"))


def test_resident_cannot_forget_another_residents_fact(server):
    handle = server.remember("A. Muller", "phone", "352 691 000 000",
                             ctx=FakeCtx("tok-muller"))
    with pytest.raises(server.NotAuthorized):
        server.forget(handle, ctx=FakeCtx("tok-weber"))
    # still there for its owner
    assert server.recall("A. Muller", "phone", ctx=FakeCtx("tok-muller"))


def test_unknown_and_foreign_handles_get_the_same_answer(server):
    handle = server.remember("A. Muller", "phone", "352 691 000 000",
                             ctx=FakeCtx("tok-muller"))
    errors = []
    for h in (handle, "fact-0000000000000000"):
        with pytest.raises(server.NotAuthorized) as exc:
            server.forget(h, ctx=FakeCtx("tok-weber"))
        errors.append(str(exc.value))
    assert errors[0] == errors[1]


def test_case_handle_is_checked_too(server):
    case = server.open_case("A. Muller", ctx=FakeCtx("tok-muller"))
    assert server.case_subject(case, ctx=FakeCtx("tok-muller")) == "A. Muller"
    with pytest.raises(server.NotAuthorized):
        server.case_subject(case, ctx=FakeCtx("tok-weber"))


def test_staff_may_act_on_any_resident(server):
    handle = server.remember("A. Muller", "phone", "352 691 000 000",
                             ctx=FakeCtx("tok-muller"))
    assert server.forget(handle, ctx=FakeCtx("tok-desk")) is True


@pytest.mark.parametrize("ctx", [None, FakeCtx(), FakeCtx("tok-forged")])
def test_no_or_unknown_token_is_refused(server, ctx):
    with pytest.raises(server.NotAuthorized):
        server.recall("A. Muller", "address", ctx=ctx)


def test_no_token_file_fails_closed(server, monkeypatch):
    monkeypatch.delenv("MEMORY_TOKENS")
    with pytest.raises(server.NotAuthorized):
        server.recall("A. Muller", "address", ctx=FakeCtx("tok-muller"))
