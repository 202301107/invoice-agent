"""Splitting the policies, and searching them. Tests with the conn fixture need the database."""

import pytest

from invoice_agent.retrieval import closest_passages, load_passages, search_policy, split_policy
from invoice_agent.tools import ToolError

PASSAGES = load_passages()
LONG = "word " * 14 + "end."
CONTRACTS = {"V-07": "VEN-01", "V-03": "VEN-02", "V-11": "VEN-03", "V-05": "VEN-04"}


def test_lists_and_short_paragraphs_join_the_one_above_and_every_passage_keeps_its_title():
    passages = split_policy(
        "# GEN-99: Test\n\n**Applies to:** all vendors.\n\nFirst:\n\n- a\n- b\n\nShort.\n\n" + LONG
    )
    assert [(p.chunk_id, p.vendor_id, p.content) for p in passages] == [
        ("GEN-99/1", None, "GEN-99: Test\nApplies to: all vendors.\nFirst:\n- a\n- b\nShort."),
        ("GEN-99/2", None, "GEN-99: Test\nApplies to: all vendors.\n" + LONG),
    ]


def test_every_policy_is_split_and_contracts_know_their_vendor():
    assert len({p.policy_id for p in PASSAGES}) == 12
    assert len({p.chunk_id for p in PASSAGES}) == len(PASSAGES)
    assert {p.vendor_id: p.policy_id for p in PASSAGES if p.vendor_id} == CONTRACTS


def test_a_contract_without_a_vendor_is_an_error():
    """Otherwise it would count as a general rule and be shown for every vendor."""
    with pytest.raises(ValueError, match="does not name its vendor"):
        split_policy("# VEN-99: Test\n\n**Applies to:** someone.\n\nText.")


def test_the_database_holds_the_current_policies(conn):
    stored = conn.execute("SELECT chunk_id, vendor_id, content FROM policy_chunks").fetchall()
    assert sorted(stored) == sorted((p.chunk_id, p.vendor_id, p.content) for p in PASSAGES)


@pytest.mark.parametrize("vendor_id", [None, "V-01", *CONTRACTS])
def test_never_returns_another_vendors_contract(conn, vendor_id):
    question = "contract of Ferrona, Nimbora, Kestrava and Quillora about steel prices and freight"
    found = closest_passages(conn, question, vendor_id, top=100)  # everything it may ever return
    contracts = {p["policy_id"] for p in found if p["policy_id"].startswith("VEN")}
    assert contracts == ({CONTRACTS[vendor_id]} if vendor_id in CONTRACTS else set())
    assert len({p["policy_id"] for p in found}) == 8 + len(contracts)


def test_returns_three_passages_with_their_policy(conn):
    passages = search_policy(conn, "How far may a steel price be above the order?", "V-07")
    assert len(passages["passages"]) == 3
    assert "VEN-01" in [p["policy_id"] for p in passages["passages"]]


@pytest.mark.parametrize(
    ("vendor_id", "question"),
    [
        ("V-03", "What is the price tolerance for this vendor?"),  # ranked 4th without the name
        ("V-07", "Does the higher price limit also cover safety goods?"),  # so did this one
    ],
)
def test_the_vendors_own_contract_comes_first(conn, vendor_id, question):
    assert closest_passages(conn, question, vendor_id)[0]["policy_id"] == CONTRACTS[vendor_id]


@pytest.mark.parametrize("vendor_id", ["V-01", *CONTRACTS, None])
def test_says_only_yes_or_no_about_a_contract(conn, vendor_id):
    """Even when the contract is not in the top 3. Without a vendor it is unknown."""
    result = search_policy(conn, "When is an invoice a duplicate?", vendor_id)
    expected = None if vendor_id is None else vendor_id in CONTRACTS
    assert result["vendor_has_own_contract"] is expected


def test_errors_say_what_to_do_instead(conn):
    with pytest.raises(ToolError, match="find_vendor"):
        search_policy(conn, "freight", "V-99")
    with pytest.raises(ToolError, match="empty"):
        search_policy(conn, " ", None)
