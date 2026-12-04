"""Anonymous transport of a strictly allowlisted public research feed.

No market-data acquisition, account access, broker operations, or credentials.
Source timestamps are immutable: a copied old report remains an old report.
"""
import copy
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ORIGIN = "https://trading-intelligence-feed.stonyvenus4097.chatgpt.site"
ROUTES = {"europe": "EUROPE", "usa": "USA", "quant": "QUANT"}
MAX_BYTES = 262144
NUMBERS = {"close", "change_pct", "sma50", "sma200", "distance_sma200_pct",
           "rsi14", "atr14", "hv30_pct", "rvol20", "drawdown_high_pct",
           "drawdown_close_pct", "bandwidth20_pct", "bandwidth_percentile252", "bars"}
DIAGNOSTICS = {"attempted", "series_calculable", "independently_validated",
               "missing", "errors", "options_contracts"}
RECORD = {"symbol", "as_of", "as_of_kind", "source", "interval", "quality",
          "anomaly_count"} | NUMBERS
OPTION = {"symbol", "expiry", "type", "strike", "bid", "ask", "multiplier",
          "updated_at", "source", "quality"}
SOXL_NUMBERS = {"vol20_abs_pct", "soxx_close", "spy_close", "soxx_sma200",
                "spy_sma200", "soxx_dist_pct", "spy_dist_pct",
                "threshold_fixed_sma", "week_return_pct"}
SOXL = {"as_of", "weekly_confirmed", "signal_validated", "state",
        "entry_conditions", "exit_conditions"} | SOXL_NUMBERS
TOP = {"schema_version", "generated_at", "session", "last_expected_session",
       "source_run_id", "source_run_attempt", "data_mode", "records",
       "diagnostics", "status", "orders_allowed", "options", "soxl"}
RUNTIME = {"served_at", "freshness"}


class Rejected(ValueError):
    """Controlled error code, never a provider response or credential."""


def require(condition, code):
    if not condition:
        raise Rejected(code)


def fields(value, allowed, required=()):
    require(type(value) is dict, "object_required")
    require(set(value) <= allowed, "unexpected_field")
    require(set(required) <= set(value), "missing_field")


def instant(value):
    require(type(value) is str and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value),
        "invalid_timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        raise Rejected("invalid_timestamp") from None


def day(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "invalid_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Rejected("invalid_date") from None


def number(value, nullable=False):
    require((nullable and value is None) or
            (type(value) in (int, float) and math.isfinite(value) and abs(value) <= 1e15),
            "invalid_number")


def count(value, maximum=1000000):
    require(type(value) is int and 0 <= value <= maximum, "invalid_count")


def symbol(value):
    require(type(value) is str and re.fullmatch(r"[A-Z0-9.^=\-]{1,24}", value), "invalid_symbol")


def validate(payload, expected_session, now=None):
    """Validate the public schema and remove only known ephemeral envelope fields.

    Does not upgrade preliminary values or assess their market correctness.
    Reports older than 30 minutes can be transported only as historical context;
    consumers must calculate age from the unchanged generated_at themselves.
    """
    now = now or datetime.now(timezone.utc)
    fields(payload, TOP | RUNTIME, TOP - {"soxl"})
    require(payload["schema_version"] == "1.0", "unsupported_schema")
    require(payload["session"] == expected_session, "wrong_session")
    require(payload["data_mode"] == "live" and payload["status"] == "research_only"
            and payload["orders_allowed"] is False, "unsafe_mode")
    generated = instant(payload["generated_at"])
    require(generated <= now, "future_report")
    expected_day = day(payload["last_expected_session"])
    require(expected_day <= now.date(), "future_session")
    require(type(payload["source_run_id"]) is str and
            re.fullmatch(r"[1-9]\d{0,23}", payload["source_run_id"]), "invalid_run_id")
    count(payload["source_run_attempt"])
    require(payload["source_run_attempt"] > 0, "invalid_run_attempt")
    # Dynamic HTTP metadata must not become a static claim of freshness.
    if "served_at" in payload:
        require(instant(payload["served_at"]) <= now, "future_served_at")
    if "freshness" in payload:
        f = payload["freshness"]
        fields(f, {"report_age_seconds", "data_time_precision", "oldest_session_date",
                   "newest_session_date"}, {"report_age_seconds", "data_time_precision",
                                            "oldest_session_date", "newest_session_date"})
        count(f["report_age_seconds"], 10**12)
        require(f["data_time_precision"] == "session_date", "invalid_time_precision")
        for key in ("oldest_session_date", "newest_session_date"):
            require(f[key] is None or day(f[key]) <= now.date(), "future_session")
    records = payload["records"]
    require(type(records) is list and len(records) <= 200, "invalid_records")
    seen = set()
    for r in records:
        fields(r, RECORD, {"symbol", "as_of", "as_of_kind", "source", "interval",
                           "quality", "anomaly_count", "close"})
        symbol(r["symbol"])
        require(r["symbol"] not in seen, "duplicate_symbol")
        seen.add(r["symbol"])
        require(day(r["as_of"]) == expected_day, "wrong_record_date")
        require(r["as_of_kind"] == "session_date" and r["interval"] == "1d", "invalid_interval")
        require(r["quality"] == "single_source_preliminary", "invalid_quality")
        require(r["source"] in {"EODHD", "ALPACA", "TRADYTICS", "CBOE", "CME"}, "invalid_source")
        count(r["anomaly_count"], 100000)
        number(r["close"])
        require(r["close"] > 0, "invalid_close")
        for k in NUMBERS & set(r):
            number(r[k], nullable=k != "close")
            if k == "bars" and r[k] is not None:
                count(r[k])
            if k in {"rsi14", "bandwidth_percentile252"} and r[k] is not None:
                require(0 <= r[k] <= 100, "invalid_percentage")
    d = payload["diagnostics"]
    fields(d, DIAGNOSTICS, DIAGNOSTICS)
    for value in d.values():
        count(value)
    require(d["independently_validated"] == 0, "independent_validation_not_certified")
    require(d["series_calculable"] == len(records) and d["attempted"] >= len(records)
            and d["missing"] == d["attempted"] - len(records), "inconsistent_coverage")
    options = payload["options"]
    require(type(options) is list and len(options) <= 3000, "invalid_options")
    require(d["options_contracts"] == len(options), "inconsistent_options_count")
    for o in options:
        fields(o, OPTION, OPTION)
        symbol(o["symbol"])
        require(o["source"] == "TRADYTICS" and o["quality"] == "provider_only_not_executable",
                "invalid_option_quality")
        require(o["type"] in {"call", "put"}, "invalid_option_type")
        require(day(o["expiry"]) >= generated.date(), "expiry_precedes_source_report")
        require(instant(o["updated_at"]) <= now, "future_option")
        for key in ("strike", "bid", "ask", "multiplier"):
            number(o[key])
        require(o["strike"] > 0 and 0 <= o["bid"] <= o["ask"] and o["ask"] > 0
                and o["multiplier"] == 100, "invalid_option_quote")
    if "soxl" in payload:
        s = payload["soxl"]
        fields(s, SOXL, {"as_of", "weekly_confirmed", "signal_validated", "state"})
        require(expected_session == "QUANT" and day(s["as_of"]) == expected_day, "wrong_soxl_session")
        require(type(s["weekly_confirmed"]) is bool and s["signal_validated"] is False
                and s["state"] == "preliminary", "invalid_soxl_state")
        for key in SOXL_NUMBERS & set(s):
            number(s[key])
        for key in {"entry_conditions", "exit_conditions"} & set(s):
            require(type(s[key]) is list and len(s[key]) == 3
                    and all(type(v) is bool for v in s[key]), "invalid_soxl_conditions")
    return {key: copy.deepcopy(value) for key, value in payload.items() if key in TOP}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(path):
    try:
        req = Request(ORIGIN + "/" + path + ".json", headers={
            "Accept": "application/json", "User-Agent": "TradingIntelligencePublicMirror/1.0"})
        with build_opener(NoRedirect).open(req, timeout=20) as response:
            require(response.status == 200, "origin_not_200")
            require(response.headers.get_content_type() == "application/json", "origin_not_json")
            raw = response.read(MAX_BYTES + 1)
            require(len(raw) <= MAX_BYTES, "payload_too_large")
        return json.loads(raw.decode("utf-8"), parse_constant=lambda _: (_ for _ in ()).throw(Rejected("nonfinite_json")))
    except HTTPError as exc:
        raise Rejected("origin_http_" + str(exc.code)) from None
    except (URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError):
        raise Rejected("origin_unavailable_or_invalid_json") from None


def serial(value):
    return json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True, allow_nan=False) + "\n"


def collect(folder, getter=fetch, now=None):
    """One attempt per endpoint; failed modules leave prior static files intact."""
    fixed_now = now
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    snapshots = {}
    errors = []
    for path, session in ROUTES.items():
        prior = None
        target = folder / (path + ".json")
        if target.exists():
            prior = validate(json.loads(target.read_text("utf-8")), session, fixed_now)
            snapshots[path] = prior
        try:
            received = getter(path)
            # A server timestamps its response after the request begins. Capture
            # the validation clock after receiving it; explicit test clocks stay fixed.
            received_now = fixed_now or datetime.now(timezone.utc)
            payload = validate(received, session, received_now)
            require(prior is None or instant(payload["generated_at"]) >= instant(prior["generated_at"]),
                    "origin_regressed")
            if prior is not None and payload["generated_at"] == prior["generated_at"]:
                require(payload == prior, "same_timestamp_changed_payload")
            snapshots[path] = payload
            age = int((received_now - instant(payload["generated_at"])).total_seconds())
            print(f"{session}: validated public schema; source_age_seconds={age}; "
                  + ("historical_context_only" if age > 1800 else "consumer_freshness_check_required"))
        except Rejected as exc:
            errors.append(path)
            print(f"{session}: {exc}; previous snapshot retained if present")
    if not snapshots:
        raise Rejected("no_valid_public_snapshot")
    snapshots["latest"] = max(snapshots.values(), key=lambda p: instant(p["generated_at"]))
    # All downloads/validations finish before writing. Git commits the resulting
    # selected files as one tree; each local replacement is atomic too.
    changed = []
    for path, payload in snapshots.items():
        target = folder / (path + ".json")
        encoded = serial(payload)
        if target.exists() and target.read_text("utf-8") == encoded:
            continue
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as handle:
            handle.write(encoded)
            staged = handle.name
        os.replace(staged, target)
        changed.append(target.name)
    print("Changed files: " + (", ".join(changed) or "none"))
    return changed, errors


def main(folder=None, getter=fetch, now=None):
    changed, errors = collect(folder or Path(__file__).parent, getter, now)
    if len(errors) == len(ROUTES):
        raise Rejected("all_origins_failed")
    if errors:
        print("Partial mirror: " + ", ".join(errors))
    return changed, errors


if __name__ == "__main__":
    try:
        main()
    except (Rejected, OSError, json.JSONDecodeError) as exc:
        print("Mirror failed: " + (str(exc) if isinstance(exc, Rejected) else type(exc).__name__))
        raise SystemExit(1) from None

