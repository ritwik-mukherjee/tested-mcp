import json

import pytest

from tested_mcp.mcp_gen.safety import ApprovalError, ApprovalStore

PREVIEW = {"method": "POST", "url": "http://a.local/x", "body": {"a": 1}}


@pytest.fixture
def store(tmp_path):
    return ApprovalStore(tmp_path / "approvals")


def test_token_works_once_for_the_approved_request(store):
    token = store.approve(store.request("fp-1", PREVIEW))
    store.consume(token, "fp-1")
    with pytest.raises(ApprovalError, match="already used or never issued"):
        store.consume(token, "fp-1")


def test_token_is_rejected_and_burned_for_a_different_request(store):
    token = store.approve(store.request("fp-1", PREVIEW))
    with pytest.raises(ApprovalError, match="different request"):
        store.consume(token, "fp-2")
    with pytest.raises(ApprovalError):
        store.consume(token, "fp-1")


def test_token_expires(tmp_path):
    now = [1000.0]
    store = ApprovalStore(tmp_path / "a", ttl_seconds=60, clock=lambda: now[0])
    token = store.approve(store.request("fp-1", PREVIEW))
    now[0] += 61
    with pytest.raises(ApprovalError, match="expired"):
        store.consume(token, "fp-1")


@pytest.mark.parametrize("token", ["", "made-up", "../../etc/passwd"])
def test_invented_tokens_are_rejected(store, token):
    with pytest.raises(ApprovalError):
        store.consume(token, "fp-1")


def test_a_request_id_is_not_a_token(store):
    with pytest.raises(ApprovalError):
        store.consume(store.request("fp-1", PREVIEW), "fp-1")


def test_approving_an_unknown_request_fails(store):
    with pytest.raises(ApprovalError, match="No pending request"):
        store.approve("nope")


def test_pending_shows_what_will_be_approved(store):
    assert store.pending(store.request("fp-1", PREVIEW)) == PREVIEW


def test_token_is_not_stored_in_clear(store, tmp_path):
    token = store.approve(store.request("fp-1", PREVIEW))
    stored = "".join(f.name + f.read_text() for f in tmp_path.rglob("*") if f.is_file())
    assert token not in stored
    assert json.dumps(PREVIEW["body"]) in stored
