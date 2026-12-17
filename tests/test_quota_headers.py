"""Response-aware quota reconciliation tests (offline, no provider)."""
import datetime as dt
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import quota_headers as QH
from crossover.quota import QuotaBlocked, QuotaExhausted, QuotaMisconfigured


def headers(limit_month=500, rem_month=499, limit_min=30, rem_min=29):
    return {
        "X-RateLimit-Limit-Month": str(limit_month),
        "X-RateLimit-Remaining-Month": str(rem_month),
        "X-RateLimit-Limit-Min": str(limit_min),
        "X-RateLimit-Remaining-Min": str(rem_min),
    }


def ledger(**kw):
    kw.setdefault("clock", D.FixedClock(support.utc(6, 0)))
    return QH.ProviderQuotaLedger(provider_namespace="RAILRADAR",
                                  usage_period="test-period", **kw)


class ParseTests(unittest.TestCase):
    def test_case_insensitive_headers(self):
        snap = QH.parse_quota_headers(
            {"x-ratelimit-limit-month": "500", "X-RATELIMIT-REMAINING-MONTH": "499",
             "X-RateLimit-Limit-Min": "30", "X-Ratelimit-Remaining-Min": "29"},
            provider_namespace="RAILRADAR", usage_period="p",
            observed_at=support.utc(6, 0))
        self.assertEqual((snap.limit_month, snap.remaining_month,
                          snap.limit_min, snap.remaining_min), (500, 499, 30, 29))

    def test_missing_header_rejected(self):
        bad = headers()
        del bad["X-RateLimit-Limit-Min"]
        with self.assertRaises(QH.QuotaHeaderInvalid):
            QH.parse_quota_headers(bad, provider_namespace="R", usage_period="p",
                                   observed_at=support.utc(6, 0))

    def test_malformed_and_negative_rejected(self):
        for key, value in (("X-RateLimit-Limit-Month", "many"),
                           ("X-RateLimit-Remaining-Min", "29.5"),
                           ("X-RateLimit-Limit-Min", "-1"),
                           ("X-RateLimit-Remaining-Month", True)):
            bad = headers()
            bad[key] = value
            with self.assertRaises(QH.QuotaHeaderInvalid):
                QH.parse_quota_headers(bad, provider_namespace="R",
                                       usage_period="p",
                                       observed_at=support.utc(6, 0))

    def test_contradictory_rejected(self):
        with self.assertRaises(QH.QuotaHeaderInvalid):
            QH.parse_quota_headers(headers(rem_month=501), provider_namespace="R",
                                   usage_period="p", observed_at=support.utc(6, 0))
        with self.assertRaises(QH.QuotaHeaderInvalid):
            QH.parse_quota_headers(headers(rem_min=31), provider_namespace="R",
                                   usage_period="p", observed_at=support.utc(6, 0))


class LedgerTests(unittest.TestCase):
    def test_no_snapshot_fails_closed(self):
        with self.assertRaises(QuotaMisconfigured):
            ledger().check_before_poll()

    def test_gate_passes_with_fresh_snapshot(self):
        led = ledger()
        snap = led.record_snapshot(headers(), observed_at=support.utc(6, 0))
        self.assertIs(led.check_before_poll(support.utc(6, 5)), snap)

    def test_stale_snapshot_fails_closed(self):
        led = ledger(max_snapshot_age_seconds=60)
        led.record_snapshot(headers(), observed_at=support.utc(6, 0))
        with self.assertRaises(QH.QuotaHeaderInvalid):
            led.check_before_poll(support.utc(6, 2))

    def test_out_of_order_snapshot_rejected(self):
        led = ledger()
        led.record_snapshot(headers(), observed_at=support.utc(6, 0))
        with self.assertRaises(QH.QuotaHeaderInvalid):
            led.record_snapshot(headers(rem_month=498),
                                observed_at=support.utc(5, 59))

    def test_decreasing_and_unchanged_remaining(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=499), observed_at=support.utc(6, 0))
        led.record_snapshot(headers(rem_month=498), observed_at=support.utc(6, 1))
        led.record_snapshot(headers(rem_month=498), observed_at=support.utc(6, 2))
        self.assertEqual(len(led.epochs()), 0)
        self.assertEqual(led.latest().remaining_month, 498)

    def test_increase_opens_epoch_without_reset_claim(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=498), observed_at=support.utc(6, 0))
        led.note_local_attempt()
        led.record_snapshot(headers(rem_month=500), observed_at=support.utc(6, 1))
        epochs = led.epochs()
        self.assertEqual(len(epochs), 1)
        self.assertEqual(led.post_snapshot_attempts(), 0)
        self.assertIn("not claimed", epochs[0].note)

    def test_zero_remaining_blocks(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=0), observed_at=support.utc(6, 0))
        with self.assertRaises(QuotaExhausted):
            led.check_before_poll(support.utc(6, 0))
        led2 = ledger()
        led2.record_snapshot(headers(rem_min=0), observed_at=support.utc(6, 0))
        with self.assertRaises(QuotaExhausted):
            led2.check_before_poll(support.utc(6, 0))

    def test_post_snapshot_attempts_block(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=2), observed_at=support.utc(6, 0))
        led.note_local_attempt()
        led.note_local_attempt()
        self.assertEqual(led.effective_remaining_month(), 0)
        with self.assertRaises(QuotaExhausted):
            led.check_before_poll(support.utc(6, 0))

    def test_concurrent_attempts_accounted(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=500), observed_at=support.utc(6, 0))
        threads = [threading.Thread(target=led.note_local_attempt) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(led.post_snapshot_attempts(), 50)
        self.assertEqual(led.effective_remaining_month(), 450)

    def test_timeout_counts_without_snapshot(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=499), observed_at=support.utc(6, 0))
        out = led.record_transport_outcome("timeout", {}, observed_at=support.utc(6, 1))
        self.assertEqual(out, "counted_without_snapshot")
        self.assertEqual(led.effective_remaining_month(), 498)

    def test_429_with_headers_refreshes_snapshot(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=10, rem_min=0),
                            observed_at=support.utc(6, 0))
        out = led.record_transport_outcome(429, headers(rem_month=9, rem_min=0),
                                           observed_at=support.utc(6, 1))
        self.assertEqual(out, "snapshot_recorded")
        with self.assertRaises(QuotaExhausted):
            led.check_before_poll(support.utc(6, 1))

    def test_soft_stop_background_only(self):
        led = ledger()
        led.record_snapshot(headers(limit_month=100, rem_month=20),
                            observed_at=support.utc(6, 0))
        with self.assertRaises(QuotaBlocked):
            led.check_before_poll(support.utc(6, 0), priority="background")
        led.check_before_poll(support.utc(6, 0), priority="imminent")
        with self.assertRaises(QuotaMisconfigured):
            led.check_before_poll(support.utc(6, 0), priority="later")

    def test_restart_recovery(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=499), observed_at=support.utc(6, 0))
        led.record_snapshot(headers(rem_month=500), observed_at=support.utc(6, 1))
        records = led.export_records()
        fresh = ledger()
        fresh.restore(records, post_snapshot_attempts=3)
        self.assertEqual(len(fresh.epochs()), 1)
        self.assertEqual(fresh.effective_remaining_month(), 497)
        with self.assertRaises(QuotaMisconfigured):
            ledger().restore(records, post_snapshot_attempts=-1)
        with self.assertRaises(QH.QuotaHeaderInvalid):
            ledger().restore([{"bogus": 1}])

    def test_minute_balance_is_snapshot_signal_not_decremented(self):
        # remaining_min is the provider's timestamped signal for its own
        # clock minute. Local post-snapshot attempts decrement only the
        # monthly view; same-minute enforcement belongs to the Phase 2
        # atomic store, never to this ledger.
        led = ledger()
        led.record_snapshot(headers(rem_month=499, rem_min=5),
                            observed_at=support.utc(6, 0))
        led.note_local_attempt()
        led.note_local_attempt()
        self.assertEqual(led.latest().remaining_min, 5)
        self.assertEqual(led.effective_remaining_month(), 497)
        led.check_before_poll(support.utc(6, 0))

    def test_zero_minute_blocks_while_month_remains(self):
        led = ledger()
        led.record_snapshot(headers(rem_month=499, rem_min=0),
                            observed_at=support.utc(6, 0))
        with self.assertRaises(QuotaExhausted):
            led.check_before_poll(support.utc(6, 0))

    def test_snapshot_roundtrip(self):
        led = ledger()
        snap = led.record_snapshot(headers(), observed_at=support.utc(6, 0),
                                   endpoint="lookup")
        clone = QH.ProviderQuotaSnapshot.from_record(snap.to_record())
        self.assertEqual(clone, snap)


if __name__ == "__main__":
    unittest.main()
