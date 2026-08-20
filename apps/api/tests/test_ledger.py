"""Hash-chained audit ledger (PRD §11.5, §12.1)."""

from datetime import datetime, timedelta, timezone

from app.ledger import GENESIS_HASH, Ledger

NOW = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)


def test_the_first_entry_chains_to_the_genesis_hash():
    ledger = Ledger()
    entry = ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    assert entry.seq == 1
    assert entry.prev_hash == GENESIS_HASH


def test_entries_chain_in_order():
    ledger = Ledger()
    first = ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    second = ledger.append("operator", "alert_acknowledged", {"zone_id": "Z05"}, ts=NOW + timedelta(seconds=5))
    assert second.seq == 2
    assert second.prev_hash == first.hash


def test_a_fresh_ledger_verifies_intact():
    ledger = Ledger()
    for i in range(5):
        ledger.append("system", "alert_opened", {"zone_id": f"Z0{i}"}, ts=NOW + timedelta(seconds=i))
    intact, n = ledger.verify()
    assert intact is True
    assert n == 5


def test_an_empty_ledger_verifies_intact_with_zero_entries():
    assert Ledger().verify() == (True, 0)


def test_editing_a_payload_after_the_fact_breaks_verification():
    ledger = Ledger()
    ledger.append("system", "alert_opened", {"zone_id": "Z05", "crs": 75.9}, ts=NOW)
    ledger.append("operator", "alert_acknowledged", {"zone_id": "Z05"}, ts=NOW + timedelta(seconds=5))
    # Simulate direct tampering with the stored row -- the payload_hash and
    # chain hash were computed over the original value.
    ledger._entries[0].payload["crs"] = 10.0
    intact, n = ledger.verify()
    assert intact is False
    assert n == 2


def test_reordering_entries_breaks_verification():
    ledger = Ledger()
    ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    ledger.append("system", "alert_closed", {"zone_id": "Z05"}, ts=NOW + timedelta(minutes=10))
    ledger._entries.reverse()
    assert ledger.verify()[0] is False


def test_two_identical_payloads_produce_different_hashes_by_position():
    """Same event content twice must not collide -- each entry's hash also
    commits to its own seq/ts/prev_hash, not just the payload."""
    ledger = Ledger()
    first = ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    second = ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW + timedelta(seconds=2))
    assert first.payload_hash == second.payload_hash  # same content
    assert first.hash != second.hash  # different position in the chain


def test_reset_clears_the_chain():
    ledger = Ledger()
    ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    ledger.reset()
    assert ledger.entries == []
    entry = ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    assert entry.seq == 1
    assert entry.prev_hash == GENESIS_HASH


def test_entries_returns_a_copy_not_the_live_list():
    ledger = Ledger()
    ledger.append("system", "alert_opened", {"zone_id": "Z05"}, ts=NOW)
    snapshot = ledger.entries
    snapshot.clear()
    assert len(ledger.entries) == 1
