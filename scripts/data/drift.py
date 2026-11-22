"""Data-quality profiles and drift detection.

A *profile* summarizes one window of data: counts plus categorical
distributions (event mix, rating histogram, latency bins, user ages, movie
genres, ...). It is plain JSON so a reference profile can be committed and
compared with later windows.

``compare(reference, current)`` returns findings of three kinds:

  schema   absolute limits on the current window alone: share of unparseable
           lines, share of each event kind with out-of-range values, API answers that
           break the schema, /recommend failures, latency, personalization.
  drift    Population Stability Index (PSI) per distribution, minus the PSI that
           sampling noise alone would give (see psi_noise_floor). Excess < 0.1 is
           stable, 0.1-0.25 a moderate shift (warn), > 0.25 a strong one (alert).
  shift    rare categories PSI hides: a category whose share changed by 3x or
           more (warn; 10x alert), or one absent from the reference that now
           makes up at least 0.5% of the window.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import math
from typing import Any, Iterable

from scripts.data.kafka_parser import (
    COLLECTOR_STATUS, EMPTY, ParseFailure, ParseResult, RateEvent, RecommendationEvent, WatchEvent,
)
from scripts.data.schema import MovieInfo, UserProfile, check_event

PROFILE_VERSION = 1
LATENCY_BUDGET_MS = 800
NOT_DATA_PROBLEMS = {COLLECTOR_STATUS, EMPTY}  # kcat chatter, blank lines
MAX_EXAMPLES = 3

DRIFT_DISTRIBUTIONS = (
    "event_kind", "rating", "watch_minute", "request_status", "response_time",
    "watch_movie_known", "user_age", "user_gender", "user_occupation", "movie_genre", "movie_decade",
)

DEFAULT_THRESHOLDS: dict[str, float] = {
    "parse_failure_rate.warn": 0.001, "parse_failure_rate.alert": 0.01,
    "violation_rate.warn": 0.001, "violation_rate.alert": 0.01,
    "api_schema_error_rate.warn": 0.0, "api_schema_error_rate.alert": 0.01,
    "api_unavailable_rate.warn": 0.0, "api_unavailable_rate.alert": 0.2,
    "request_success_rate.warn": 0.98, "request_success_rate.alert": 0.9,
    "over_latency_budget_rate.warn": 0.01, "over_latency_budget_rate.alert": 0.05,
    "personalization_rate.warn": 0.10,
    "psi.warn": 0.1, "psi.alert": 0.25,
    "share_ratio.warn": 3.0, "share_ratio.alert": 10.0,
    "min_samples": 100,       # both windows need this many observations for PSI
    "min_category_count": 20,  # a category needs this many to trigger a share shift
    "new_category_min_share": 0.005,  # ignore brand-new categories below 0.5% of the window
}

SEVERITY_ORDER = {"alert": 3, "warn": 2, "ok": 1, "skipped": 0}


def _bin(value: float, edges: list[float], labels: list[str]) -> str:
    for edge, label in zip(edges, labels):
        if value < edge:
            return label
    return labels[-1]


MINUTE_EDGES, MINUTE_LABELS = [1, 15, 30, 60, 90, 120], ["0", "1-14", "15-29", "30-59", "60-89", "90-119", "120+"]
LATENCY_EDGES, LATENCY_LABELS = [50, 200, 500, LATENCY_BUDGET_MS], ["<50", "50-199", "200-499", "500-799", "800+"]
AGE_EDGES, AGE_LABELS = [18, 25, 35, 45, 50, 56], ["<18", "18-24", "25-34", "35-44", "45-49", "50-55", "56+"]


class ProfileBuilder:
    """Accumulate a profile from parsed Kafka lines and sampled API answers."""

    def __init__(self, known_movies: set[str] | None = None, now: datetime | None = None):
        self.known_movies = known_movies
        self.now = now
        self.counts: Counter[str] = Counter()
        self.dists: dict[str, Counter[str]] = {}
        self.examples: dict[str, list[str]] = {}
        self.first: datetime | None = None
        self.last: datetime | None = None
        self._users: set[str] = set()
        self._result_lists: Counter[bytes] = Counter()

    def _inc(self, dist: str, key: str, n: int = 1) -> None:
        self.dists.setdefault(dist, Counter())[key] += n

    def add_example(self, key: str, text: str) -> None:
        bucket = self.examples.setdefault(key, [])
        if len(bucket) < MAX_EXAMPLES:
            bucket.append(text[:300])

    def add(self, result: ParseResult) -> None:
        self.counts["lines"] += 1
        if isinstance(result, ParseFailure):
            self.counts["failures"] += 1
            if result.reason not in NOT_DATA_PROBLEMS:
                self.counts["data_failures"] += 1
                self._inc("event_kind", "failure")
            self._inc("parse_failure", result.reason)
            self.add_example(result.reason, result.line)
            return
        self.counts["events"] += 1
        self._inc("event_kind", result.kind)
        self._users.add(result.user_id)
        self.first = result.timestamp if self.first is None else min(self.first, result.timestamp)
        self.last = result.timestamp if self.last is None else max(self.last, result.timestamp)
        violations = check_event(result, self.now)
        if violations:
            self.counts["violating_events"] += 1
            self.counts[f"violating_events.{result.kind}"] += 1
            for violation in violations:
                key = f"{result.kind}.{violation.field}.{violation.code}"
                self._inc("violation", key)
                self.add_example(key, f"user {result.user_id} at {result.timestamp:%Y-%m-%dT%H:%M:%S}: {violation}")
            return  # keep invalid values out of the distributions
        if isinstance(result, WatchEvent):
            self._inc("watch_minute", _bin(result.minute, MINUTE_EDGES, MINUTE_LABELS))
            if self.known_movies is not None:
                self._inc("watch_movie_known", "known" if result.movie_id in self.known_movies else "unknown")
        elif isinstance(result, RateEvent):
            self._inc("rating", str(result.rating))
        elif isinstance(result, RecommendationEvent):
            self.counts["requests"] += 1
            self._inc("request_status", str(result.status))
            self._inc("response_time", _bin(result.response_time_ms, LATENCY_EDGES, LATENCY_LABELS))
            if result.status == 200:
                self.counts["requests_ok"] += 1
                self._result_lists[hashlib.sha1(",".join(result.results).encode()).digest()] += 1
                if result.response_time_ms > LATENCY_BUDGET_MS:
                    self.counts["requests_over_budget"] += 1

    def add_all(self, results: Iterable[ParseResult]) -> "ProfileBuilder":
        for result in results:
            self.add(result)
        return self

    def add_api_outcome(self, kind: str, outcome: str) -> None:
        """outcome is one of ok, not_found, schema_error, unavailable, error."""
        self._inc("api_outcome", f"{kind}.{outcome}")

    def add_user(self, user: UserProfile) -> None:
        self.add_api_outcome("user", "ok")
        self._inc("user_age", _bin(user.age, AGE_EDGES, AGE_LABELS))
        self._inc("user_gender", user.gender)
        self._inc("user_occupation", user.occupation)
        for field, _ in user.extra:
            self._inc("user_extra_field", field)

    def add_movie(self, movie: MovieInfo) -> None:
        self.add_api_outcome("movie", "ok")
        for genre in movie.genres or ("(none)",):
            self._inc("movie_genre", genre)
        decade = f"{movie.release_date.year // 10 * 10}s" if movie.release_date else "unknown"
        self._inc("movie_decade", decade)

    def build(self, source: str = "") -> dict[str, Any]:
        counts = dict(self.counts)
        counts["distinct_users"] = len(self._users)
        counts["distinct_result_lists"] = len(self._result_lists)
        counts["most_common_list_count"] = max(self._result_lists.values(), default=0)
        return {
            "version": PROFILE_VERSION,
            "meta": {
                "source": source,
                "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "first_event": self.first.isoformat() if self.first else None,
                "last_event": self.last.isoformat() if self.last else None,
            },
            "counts": counts,
            "distributions": {name: dict(sorted(c.items())) for name, c in sorted(self.dists.items())},
            "examples": self.examples,
        }


# --- comparison ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    check: str     # "schema", "drift", "shift"
    metric: str
    severity: str  # "ok", "warn", "alert", "skipped"
    value: float | None
    threshold: str
    message: str


def psi(reference: dict[str, int], current: dict[str, int], smoothing: float = 0.5) -> float:
    """Population Stability Index of two categorical count dicts, with additive smoothing."""
    keys = set(reference) | set(current)
    ref_total = sum(reference.values()) + smoothing * len(keys)
    cur_total = sum(current.values()) + smoothing * len(keys)
    total = 0.0
    for key in keys:
        p = (reference.get(key, 0) + smoothing) / ref_total
        q = (current.get(key, 0) + smoothing) / cur_total
        total += (q - p) * math.log(q / p)
    return total


def psi_noise_floor(categories: int, n_ref: int, n_cur: int) -> float:
    """PSI expected from sampling alone when nothing has changed.

    PSI ~ sum (q - p)^2 / p, and with no drift each (q - p) has variance
    p(1 - p)(1/n_ref + 1/n_cur), so E[PSI] ~ (K - 1)(1/n_ref + 1/n_cur).
    With 16 occupations and 100 vs 200 sampled users that is 0.23, almost the
    alert threshold, so thresholds apply to PSI minus this floor.
    """
    return max(categories - 1, 0) * (1 / n_ref + 1 / n_cur)


def _rate(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _upper(metric: str, value: float | None, t: dict[str, float], message: str, name: str | None = None) -> Finding:
    """Higher is worse. ``metric`` selects the thresholds; ``name`` labels the finding."""
    warn, alert = t.get(f"{metric}.warn"), t.get(f"{metric}.alert")
    if value is None:
        return Finding("schema", name or metric, "skipped", None, "", "no data in this window")
    severity = "alert" if alert is not None and value > alert else "warn" if warn is not None and value > warn else "ok"
    return Finding("schema", name or metric, severity, round(value, 6), f"warn > {warn}, alert > {alert}", message)


def _lower(metric: str, value: float | None, t: dict[str, float], message: str) -> Finding:
    """Lower is worse."""
    warn, alert = t.get(f"{metric}.warn"), t.get(f"{metric}.alert")
    if value is None:
        return Finding("schema", metric, "skipped", None, "", "no data in this window")
    severity = "alert" if alert is not None and value < alert else "warn" if warn is not None and value < warn else "ok"
    return Finding("schema", metric, severity, round(value, 6), f"warn < {warn}" + (f", alert < {alert}" if alert is not None else ""), message)


def schema_findings(profile: dict[str, Any], t: dict[str, float]) -> list[Finding]:
    c = profile["counts"]
    d = profile["distributions"]
    data_lines = c.get("lines", 0) - (c.get("failures", 0) - c.get("data_failures", 0))  # minus kcat chatter
    out = [
        _upper("parse_failure_rate", _rate(c.get("data_failures", 0), data_lines), t,
               "Kafka lines that do not parse: " + _top(d.get("parse_failure", {}), exclude=NOT_DATA_PROBLEMS)),
    ]
    # per event kind, so 100 bad ratings are not diluted by 100,000 watch events
    kinds = d.get("event_kind", {})
    for kind in ("watch", "rate", "request"):
        bad = {k: v for k, v in d.get("violation", {}).items() if k.startswith(kind + ".")}
        out.append(_upper("violation_rate", _rate(c.get(f"violating_events.{kind}", 0), kinds.get(kind, 0)), t,
                          f"{kind} events with out-of-range values: " + _top(bad), name=f"violation_rate[{kind}]"))
    api = d.get("api_outcome", {})
    for kind in ("user", "movie"):
        answered = sum(api.get(f"{kind}.{o}", 0) for o in ("ok", "not_found", "schema_error", "error"))
        tried = answered + api.get(f"{kind}.unavailable", 0)
        out.append(_upper("api_schema_error_rate", _rate(api.get(f"{kind}.schema_error", 0) + api.get(f"{kind}.error", 0), answered), t,
                          f"/{kind} answers that break the schema"))
        out.append(_upper("api_unavailable_rate", _rate(api.get(f"{kind}.unavailable", 0), tried), t,
                          f"/{kind} calls that timed out or failed to connect"))
    out.append(_lower("request_success_rate", _rate(c.get("requests_ok", 0), c.get("requests", 0)), t,
                      "/recommend calls answered with status 200: " + _top(d.get("request_status", {}))))
    out.append(_upper("over_latency_budget_rate", _rate(c.get("requests_over_budget", 0), c.get("requests_ok", 0)), t,
                      f"status-200 answers slower than {LATENCY_BUDGET_MS} ms"))
    # M1's definition: an answer is personalized when it is not the list everyone gets.
    # Profiles written before most_common_list_count existed cannot be judged.
    ok = c.get("requests_ok", 0)
    personalized = _rate(ok - c["most_common_list_count"], ok) if "most_common_list_count" in c else None
    out.append(_lower("personalization_rate", personalized, t,
                      f"successful answers that differ from the most common list "
                      f"({c.get('distinct_result_lists', 0):,} distinct lists in {ok:,} answers)"))
    return out


def _top(dist: dict[str, int], exclude: set[str] = frozenset(), n: int = 3) -> str:
    items = [(k, v) for k, v in sorted(dist.items(), key=lambda kv: -kv[1]) if k not in exclude][:n]
    return ", ".join(f"{k}={v:,}" for k, v in items) or "none"


def drift_findings(reference: dict[str, Any], current: dict[str, Any], t: dict[str, float]) -> list[Finding]:
    out = []
    min_samples = int(t["min_samples"])
    min_count = int(t["min_category_count"])
    for name in DRIFT_DISTRIBUTIONS:
        ref = reference["distributions"].get(name, {})
        cur = current["distributions"].get(name, {})
        n_ref, n_cur = sum(ref.values()), sum(cur.values())
        if n_ref < min_samples or n_cur < min_samples:
            if n_ref or n_cur:
                out.append(Finding("drift", name, "skipped", None, f">= {min_samples} per window",
                                   f"too few observations (reference {n_ref:,}, current {n_cur:,})"))
            continue
        value = psi(ref, cur)
        floor = psi_noise_floor(len(set(ref) | set(cur)), n_ref, n_cur)
        excess = value - floor
        severity = "alert" if excess > t["psi.alert"] else "warn" if excess > t["psi.warn"] else "ok"
        out.append(Finding("drift", name, severity, round(value, 4),
                           f"PSI - noise floor: warn > {t['psi.warn']}, alert > {t['psi.alert']}",
                           f"reference {n_ref:,} vs current {n_cur:,} observations; noise floor {floor:.3f}"))
        for key in sorted(set(ref) | set(cur)):
            p, q = ref.get(key, 0) / n_ref, cur.get(key, 0) / n_cur
            if key not in ref:
                if cur[key] >= 5 and q >= t["new_category_min_share"]:
                    out.append(Finding("shift", f"{name}[{key}]", "warn", round(q, 6), "absent from reference",
                                       f"new category: {cur[key]:,} observations ({q:.2%})"))
                continue
            if max(ref.get(key, 0), cur.get(key, 0)) < min_count:
                continue
            ratio = (q + 1e-9) / (p + 1e-9)
            factor = max(ratio, 1 / ratio)
            if factor >= t["share_ratio.warn"]:
                severity = "alert" if factor >= t["share_ratio.alert"] else "warn"
                out.append(Finding("shift", f"{name}[{key}]", severity, round(ratio, 3),
                                   f"x{t['share_ratio.warn']:g} warn, x{t['share_ratio.alert']:g} alert",
                                   f"share {p:.3%} -> {q:.3%}"))
    return out


def compare(reference: dict[str, Any], current: dict[str, Any], thresholds: dict[str, float] | None = None) -> list[Finding]:
    t = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    findings = schema_findings(current, t) + drift_findings(reference, current, t)
    return sorted(findings, key=lambda f: (-SEVERITY_ORDER[f.severity], f.check, f.metric))


def worst(findings: list[Finding]) -> str:
    return max((f.severity for f in findings), key=SEVERITY_ORDER.__getitem__, default="ok")


def render_report(findings: list[Finding], reference: dict[str, Any], current: dict[str, Any]) -> str:
    def window(p: dict[str, Any]) -> str:
        m = p["meta"]
        return f"{m.get('first_event') or '?'} to {m.get('last_event') or '?'} ({m.get('source') or 'unknown source'})"

    c = current["counts"]
    lines = [
        "# Data quality report",
        "",
        f"Overall: **{worst(findings).upper()}**",
        "",
        f"- Reference window: {window(reference)}",
        f"- Current window: {window(current)}",
        f"- Current window counts: {c.get('lines', 0):,} lines, {c.get('events', 0):,} events, "
        f"{c.get('data_failures', 0):,} unparseable, {c.get('violating_events', 0):,} with invalid values, "
        f"{c.get('requests', 0):,} /recommend calls, {c.get('distinct_users', 0):,} users",
        "",
        "| Severity | Check | Metric | Value | Threshold | Detail |",
        "|---|---|---|---|---|---|",
    ]
    for f in findings:
        value = "" if f.value is None else f"{f.value:g}"
        lines.append(f"| {f.severity} | {f.check} | `{f.metric}` | {value} | {f.threshold} | {_cell(f.message)} |")
    if current.get("examples"):
        lines += ["", "## Examples of rejected input", ""]
        for key, examples in sorted(current["examples"].items()):
            lines.append(f"- `{key}`: " + "; ".join(f"`{_cell(e)}`" for e in examples))
    return "\n".join(lines) + "\n"


def summary_row(reference: dict[str, Any], current: dict[str, Any], thresholds: dict[str, float] | None = None) -> dict[str, Any]:
    """The headline numbers of one window, for a table across many windows."""
    findings = compare(reference, current, thresholds)
    by = {f.metric: f for f in findings}
    drift = [f for f in findings if f.check == "drift" and f.value is not None]
    top = max(drift, key=lambda f: f.value, default=None)
    flagged = [f"{f.metric} ({f.severity})" for f in findings if f.severity in ("warn", "alert")]
    violations = [f.value for f in findings if f.metric.startswith("violation_rate[") and f.value is not None]
    return {
        "window": current["meta"].get("first_event"),
        "lines": current["counts"].get("lines", 0),
        "overall": worst(findings),
        "parse_failure_rate": by["parse_failure_rate"].value,
        "max_violation_rate": max(violations, default=None),
        "request_success_rate": by["request_success_rate"].value,
        "over_latency_budget_rate": by["over_latency_budget_rate"].value,
        "personalization_rate": by["personalization_rate"].value,
        "max_psi": top.value if top else None,
        "max_psi_metric": top.metric if top else None,
        "flagged": flagged,
    }


def render_summary(rows: list[dict[str, Any]]) -> str:
    def pct(value: float | None) -> str:
        return "" if value is None else f"{value:.1%}"

    rows = sorted(rows, key=lambda r: r["window"] or "")
    counts = Counter(r["overall"] for r in rows)
    lines = [
        "# Data quality across windows",
        "",
        f"{len(rows)} windows: " + ", ".join(f"{counts[s]} {s}" for s in ("alert", "warn", "ok", "skipped") if counts[s]) + ".",
        "",
        "| Window start (UTC) | Lines | Overall | Unparseable | Out-of-range (worst kind) | /recommend 200 | > 800 ms "
        "| Personalized | Largest PSI | Flagged |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        psi_text = "" if r["max_psi"] is None else f"{r['max_psi']:.3f} ({r['max_psi_metric']})"
        lines.append(
            f"| {(r['window'] or '?')[:16]} | {r['lines']:,} | {r['overall']} | {pct(r['parse_failure_rate'])} "
            f"| {pct(r['max_violation_rate'])} | {pct(r['request_success_rate'])} | {pct(r['over_latency_budget_rate'])} "
            f"| {pct(r['personalization_rate'])} | {psi_text} | {_cell(', '.join(r['flagged'])) or '-'} |"
        )
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("`", "'").replace("\n", " ")


def findings_as_dicts(findings: list[Finding]) -> list[dict[str, Any]]:
    return [asdict(f) for f in findings]
