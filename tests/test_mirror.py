"""Synthetic fixtures for transport validation, never market observations."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from mirror import Rejected, collect, main, serial, validate
from build_pages import PUBLIC_FILES, build

NOW = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
TEST_ROOT = Path(__file__).resolve().parent


def synthetic(session="QUANT"):
    # Arbitrary test numbers; no real ticker or market observation is claimed.
    return {
        "schema_version": "1.0", "generated_at": "2026-12-04T22:57:35.000Z",
        "last_expected_session": "2026-12-04", "session": session,
        "source_run_id": "123456", "source_run_attempt": 1,
        "data_mode": "live", "status": "research_only", "orders_allowed": False,
        "records": [{"symbol": "TEST", "as_of": "2026-12-04",
                     "as_of_kind": "session_date", "source": "ALPACA", "interval": "1d",
                     "quality": "single_source_preliminary", "anomaly_count": 4,
                     "close": 100, "bars": 300, "sma200": 90}],
        "options": [], "diagnostics": {"attempted": 1, "series_calculable": 1,
            "independently_validated": 0, "missing": 0, "errors": 0, "options_contracts": 0},
        "served_at": "2026-12-05T00:59:59.000Z",
        "freshness": {"report_age_seconds": 7344, "data_time_precision": "session_date",
                      "oldest_session_date": "2026-12-04", "newest_session_date": "2026-12-04"},
    }


class MirrorTests(unittest.TestCase):
    def test_old_source_timestamp_preserved_and_dynamic_metadata_removed(self):
        source = synthetic()
        actual = validate(source, "QUANT", NOW)
        self.assertEqual(source["generated_at"], actual["generated_at"])
        self.assertNotIn("served_at", actual)
        self.assertNotIn("freshness", actual)
        self.assertEqual(actual["records"][0]["anomaly_count"], 4)
        self.assertEqual(actual["diagnostics"]["independently_validated"], 0)
        self.assertIn("served_at", source)  # Input remains untouched.

    def test_secret_and_free_text_fields_rejected_at_each_level(self):
        for location in ("top", "record", "diagnostics", "freshness"):
            with self.subTest(location=location):
                payload = synthetic()
                obj = {"top": payload, "record": payload["records"][0],
                       "diagnostics": payload["diagnostics"], "freshness": payload["freshness"]}[location]
                obj["api_key"] = "synthetic-not-a-secret"
                with self.assertRaisesRegex(Rejected, "unexpected_field"):
                    validate(payload, "QUANT", NOW)

    def test_demo_and_unsafe_modes_rejected(self):
        for key, value in (("data_mode", "demo"), ("status", "executable"),
                           ("orders_allowed", True), ("orders_allowed", 0)):
            with self.subTest(key=key, value=value):
                payload = synthetic()
                payload[key] = value
                with self.assertRaisesRegex(Rejected, "unsafe_mode"):
                    validate(payload, "QUANT", NOW)

    def test_future_and_mismatched_dates_rejected(self):
        cases = [("generated_at", "2026-12-06T00:00:00Z"),
                 ("last_expected_session", "2026-12-06"),
                 ("served_at", "2026-12-06T00:00:00Z")]
        for key, value in cases:
            with self.subTest(key=key):
                payload = synthetic()
                payload[key] = value
                with self.assertRaises(Rejected):
                    validate(payload, "QUANT", NOW)
        payload = synthetic()
        payload["records"][0]["as_of"] = "2026-12-03"
        with self.assertRaisesRegex(Rejected, "wrong_record_date"):
            validate(payload, "QUANT", NOW)

    def test_wrong_session_and_missing_required_field_rejected(self):
        with self.assertRaisesRegex(Rejected, "wrong_session"):
            validate(synthetic("USA"), "QUANT", NOW)
        payload = synthetic()
        del payload["last_expected_session"]
        with self.assertRaisesRegex(Rejected, "missing_field"):
            validate(payload, "QUANT", NOW)

    def test_numeric_and_count_traps_rejected(self):
        for value in (True, float("nan"), float("inf"), "100", -1):
            with self.subTest(close=value):
                payload = synthetic()
                payload["records"][0]["close"] = value
                with self.assertRaises(Rejected):
                    validate(payload, "QUANT", NOW)
        payload = synthetic()
        payload["diagnostics"]["independently_validated"] = 1
        with self.assertRaisesRegex(Rejected, "independent_validation_not_certified"):
            validate(payload, "QUANT", NOW)

    def test_duplicate_symbol_and_false_coverage_rejected(self):
        payload = synthetic()
        payload["records"].append(copy.deepcopy(payload["records"][0]))
        with self.assertRaisesRegex(Rejected, "duplicate_symbol"):
            validate(payload, "QUANT", NOW)
        payload = synthetic()
        payload["diagnostics"]["series_calculable"] = 0
        with self.assertRaisesRegex(Rejected, "inconsistent_coverage"):
            validate(payload, "QUANT", NOW)

    def test_option_quality_and_secrets_rejected(self):
        payload = synthetic()
        option = {"symbol": "TEST", "expiry": "2026-12-20", "type": "call",
                  "strike": 100, "bid": 1, "ask": 2, "multiplier": 100,
                  "updated_at": "2026-12-04T21:00:00Z", "source": "TRADYTICS",
                  "quality": "provider_only_not_executable"}
        payload["options"] = [option]
        payload["diagnostics"]["options_contracts"] = 1
        self.assertEqual(validate(payload, "QUANT", NOW)["options"][0], option)
        for field, value in (("quality", "executable"), ("ask", 0), ("multiplier", 1),
                             ("updated_at", "2026-12-06T00:00:00Z"), ("account", "secret")):
            modified = copy.deepcopy(payload)
            modified["options"][0][field] = value
            with self.subTest(field=field), self.assertRaises(Rejected):
                validate(modified, "QUANT", NOW)

    def test_soxl_cannot_become_validated_or_encode_position(self):
        payload = synthetic()
        payload["soxl"] = {"as_of": "2026-12-04", "weekly_confirmed": True,
                           "signal_validated": False, "state": "preliminary",
                           "entry_conditions": [False, False, False]}
        self.assertFalse(validate(payload, "QUANT", NOW)["soxl"]["signal_validated"])
        for field, value in (("state", "long"), ("signal_validated", True),
                             ("entry_conditions", [1, False, False])):
            modified = copy.deepcopy(payload)
            modified["soxl"][field] = value
            with self.subTest(field=field), self.assertRaises(Rejected):
                validate(modified, "QUANT", NOW)

    def test_collect_unchanged_data_creates_no_new_write(self):
        getter = lambda path: synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            first, errors = collect(folder, getter, NOW)
            self.assertEqual(set(first), {"europe.json", "usa.json", "quant.json", "latest.json"})
            self.assertEqual(errors, [])
            second, errors = collect(folder, getter, NOW)
            self.assertEqual(second, [])
            self.assertEqual(errors, [])

    def test_one_module_failure_does_not_block_others(self):
        def getter(path):
            if path == "europe":
                raise Rejected("origin_http_503")
            return synthetic("USA" if path == "usa" else "QUANT")
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            changed, errors = collect(folder, getter, NOW)
            self.assertIn("usa.json", changed)
            self.assertIn("quant.json", changed)
            self.assertEqual(errors, ["europe"])
            self.assertFalse((Path(folder) / "europe.json").exists())

    def test_regression_and_same_time_mutation_retain_prior_snapshot(self):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            prior = validate(synthetic(), "QUANT", NOW)
            target = Path(folder) / "quant.json"
            target.write_text(serial(prior), "utf-8")
            def getter(path):
                payload = synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
                if path == "quant":
                    payload["generated_at"] = "2026-12-04T22:00:00Z"
                return payload
            _, errors = collect(folder, getter, NOW)
            self.assertIn("quant", errors)
            self.assertEqual(json.loads(target.read_text("utf-8")), prior)
            def changed_same_time(path):
                payload = synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
                payload["records"][0]["close"] = 101
                return payload
            _, errors = collect(folder, changed_same_time, NOW)
            self.assertIn("quant", errors)
            self.assertEqual(json.loads(target.read_text("utf-8")), prior)

    def test_validation_clock_is_captured_after_the_http_response(self):
        after = NOW + timedelta(seconds=1)
        finished = [False]
        def getter(path):
            payload = synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
            finished[0] = True
            payload["served_at"] = after.isoformat()
            return payload
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            with patch("mirror.datetime", wraps=datetime) as clock:
                clock.now.side_effect = lambda tz: after if finished[0] else NOW
                changed, errors = collect(folder, getter)
            self.assertEqual(errors, [])
            self.assertEqual(len(changed), 4)

    def test_all_origins_failed_is_failure_even_when_cache_exists(self):
        getter = lambda path: synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
        def unavailable(path):
            raise Rejected("origin_http_503")
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            collect(folder, getter, NOW)
            before = (Path(folder) / "quant.json").read_text("utf-8")
            with self.assertRaisesRegex(Rejected, "all_origins_failed"):
                main(folder, unavailable, NOW)
            self.assertEqual((Path(folder) / "quant.json").read_text("utf-8"), before)

    def test_pages_package_contains_only_validated_json_and_plain_html(self):
        getter = lambda path: synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            root = Path(folder)
            collect(root, getter, NOW)
            (root / "private-report.txt").write_text("synthetic excluded content", "utf-8")
            destination = build(root, now=NOW)
            self.assertEqual({p.name for p in destination.iterdir()}, PUBLIC_FILES)
            index = (destination / "index.html").read_text("utf-8")
            self.assertNotIn("<script", index.lower())
            self.assertIn('href="quant.json"', index)
            self.assertEqual(json.loads((destination / "quant.json").read_text("utf-8")),
                             validate(synthetic(), "QUANT", NOW))

    def test_pages_package_rejects_extra_files_in_destination(self):
        getter = lambda path: synthetic({"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}[path])
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as folder:
            root = Path(folder)
            collect(root, getter, NOW)
            destination = root / ".pages"
            destination.mkdir()
            (destination / "unexpected.txt").write_text("synthetic", "utf-8")
            with self.assertRaisesRegex(Rejected, "unexpected_pages_content"):
                build(root, now=NOW)


if __name__ == "__main__":
    unittest.main()

