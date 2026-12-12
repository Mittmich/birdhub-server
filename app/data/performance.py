"""How well pigeonator's sound decision matches reviewed recordings.

Each recording made in review mode carries pigeonator's prediction: whether a
pigeon or crow track reached consensus (minimum_detections linked detections),
which is what plays the sound. A person labels the whole video:

    landed      a pigeon or crow sat or walked on the balcony: the sound should play
    passing     a pigeon or crow flew through or touched down for a moment
    other_bird  only other birds
    no_bird     wind, light, people, ...
    unsure      cannot tell, or the video is unusable

landed is positive and other_bird/no_bird are negative. passing is neither: a
sound for a passing pigeon is not really wrong, so it is counted on its own
(passing_triggered / passing_quiet) and left out of recall and FPR, as is unsure.
"""
import datetime
import math
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional

LABELS = ("landed", "passing", "other_bird", "no_bird", "unsure")
NEGATIVE = ("other_bird", "no_bird")


def outcome(label: Optional[str], predicted: Optional[bool]) -> Optional[str]:
    """tp, fp, fn, tn, passing_triggered, passing_quiet, unsure; None if unreviewed."""
    if label is None or predicted is None:
        return None
    if label == "unsure":
        return "unsure"
    if label == "passing":
        return "passing_triggered" if predicted else "passing_quiet"
    if label == "landed":
        return "tp" if predicted else "fn"
    return "fp" if predicted else "tn"


def wilson(successes: int, total: int, z: float = 1.96) -> Dict[str, Optional[float]]:
    """A share with its 95 % Wilson interval: honest for small counts."""
    if total == 0:
        return {"value": None, "low": None, "high": None, "n": 0}
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return {"value": p, "low": max(0.0, centre - spread), "high": min(1.0, centre + spread), "n": total}


def _counts(rows: Iterable[dict], predicted_key: str = "predicted_positive") -> Counter:
    counts = Counter({key: 0 for key in ("tp", "fp", "fn", "tn", "passing_triggered", "passing_quiet", "unsure")})
    for row in rows:
        result = outcome(row["label"], row[predicted_key])
        if result:
            counts[result] += 1
    return counts


def _metrics(counts: Counter) -> Dict[str, dict]:
    tp, fp, fn, tn = counts["tp"], counts["fp"], counts["fn"], counts["tn"]
    return {
        "recall": wilson(tp, tp + fn),
        "fpr": wilson(fp, fp + tn),
        "precision": wilson(tp, tp + fp),
        "specificity": wilson(tn, fp + tn),
    }


def _week_start(timestamp: datetime.datetime) -> datetime.date:
    day = timestamp.date()
    return day - datetime.timedelta(days=day.weekday())


def _predicted_at(row: dict, k: int) -> bool:
    longest = row.get("longest_target_track")
    if longest is None:
        return bool(row["predicted_positive"])
    return longest >= k


def compute(rows: List[dict], legacy_rows: Optional[List[dict]] = None) -> dict:
    """rows: reviewed review-mode recordings, each a dict with recording_timestamp,
    label, predicted_positive, longest_target_track, minimum_detections, model,
    longest_tracks. legacy_rows: reviewed recordings from before review mode
    (all recorded because of a detection, so predicted positive)."""
    counts = _counts(rows)
    labelled = [row for row in rows if row["label"] is not None]

    # False alarms per day with reviewed videos.
    days = {row["recording_timestamp"].date() for row in labelled}
    false_alarms = {
        "value": counts["fp"] / len(days) if days else None,
        "fp": counts["fp"],
        "days": len(days),
    }

    fp_by_label = Counter({label: 0 for label in NEGATIVE})
    for row in rows:
        if outcome(row["label"], row["predicted_positive"]) == "fp":
            fp_by_label[row["label"]] += 1

    # Why landed pigeons were missed.
    misses = {"not_seen": 0, "seen_as_other_bird": 0, "too_short": 0}
    for row in rows:
        if outcome(row["label"], row["predicted_positive"]) != "fn":
            continue
        if (row.get("longest_target_track") or 0) > 0:
            misses["too_short"] += 1
        elif any(length > 0 for length in (row.get("longest_tracks") or {}).values()):
            misses["seen_as_other_bird"] += 1
        else:
            misses["not_seen"] += 1

    weeks: Dict[datetime.date, List[dict]] = defaultdict(list)
    for row in labelled:
        weeks[_week_start(row["recording_timestamp"])].append(row)
    weekly = []
    for start in sorted(weeks):
        week_counts = _counts(weeks[start])
        weekly.append({"week_start": start.isoformat(), "counts": dict(week_counts), **_metrics(week_counts)})

    models: Dict[str, List[dict]] = defaultdict(list)
    for row in labelled:
        models[row.get("model") or "unknown"].append(row)
    by_model = []
    for model in sorted(models):
        model_counts = _counts(models[model])
        by_model.append({"model": model, "counts": dict(model_counts), **_metrics(model_counts)})

    # What other minimum_detections would have done: a track of k detections.
    current = Counter(row["minimum_detections"] for row in labelled if row.get("minimum_detections"))
    current_minimum = current.most_common(1)[0][0] if current else None
    longest_seen = max([row.get("longest_target_track") or 0 for row in labelled] + [current_minimum or 0])
    sweep = []
    for k in range(1, max(10, longest_seen) + 1):
        for row in labelled:
            row["_predicted_k"] = _predicted_at(row, k)
        k_counts = _counts(labelled, "_predicted_k")
        sweep.append({"k": k, "counts": dict(k_counts), **_metrics(k_counts),
                      "false_alarms_per_day": k_counts["fp"] / len(days) if days else None})
    for row in labelled:
        row.pop("_predicted_k", None)

    legacy = None
    if legacy_rows:
        legacy_counts = Counter(
            "tp" if row["label"] == "landed" else "fp" if row["label"] in NEGATIVE else "other"
            for row in legacy_rows if row["label"] is not None)
        legacy = {"tp": legacy_counts["tp"], "fp": legacy_counts["fp"],
                  "precision": wilson(legacy_counts["tp"], legacy_counts["tp"] + legacy_counts["fp"])}

    return {
        "reviewed": len(labelled),
        "counts": dict(counts),
        **_metrics(counts),
        "false_alarms_per_day": false_alarms,
        "fp_by_label": dict(fp_by_label),
        "misses": misses,
        "weekly": weekly,
        "by_model": by_model,
        "current_minimum_detections": current_minimum,
        "sweep": sweep,
        "legacy": legacy,
    }
