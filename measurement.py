"""Deterministic checkpoint arithmetic over bounded JSON observations."""

from bisect import bisect_right
from math import isclose, isfinite
from statistics import fmean

from errors import ToolError
from plan_contracts import MEASUREMENT_DATA
from validate import SchemaError, validate

MAX_MEASUREMENT_BYTES = 1_000_000
MEASUREMENT_REVISION = 2
TEMPORAL_METRICS = {"active_rate_per_minute", "active_fraction", "max_gap_seconds"}
FORECAST_METRICS = {"hit_rate", "false_alarm_rate", "false_alarm_ratio", "brier"}
ERROR_METRICS = {"mean_abs_error", "max_abs_error"}
SAMPLE_METRICS = FORECAST_METRICS | {"success_rate"}


def checkpoint_requires_recheck(band, result):
    """Check historical proof affected by a change to the applicable measurement rules."""
    if not result or result.get("status") != "pass":
        return False
    metrics = [rule["metric"] for rule in band.get("gate", {}).get("numeric_rules", [])]
    evidence = result.get("measurement") or {}
    if TEMPORAL_METRICS.intersection(metrics) and evidence.get("revision") != MEASUREMENT_REVISION:
        return True
    has_groups = any(sum(metric in group for metric in metrics) > 1 for group in (ERROR_METRICS, FORECAST_METRICS))
    return has_groups and not evidence.get("criterion_grouped")


def validate_rules(rules, expected):
    ids = [rule["id"] for rule in rules]
    if len(ids) != len(set(ids)) or not set(ids) <= expected:
        raise ToolError("E_NOGATE", "numeric_rules 每条须引用不同的判据编号，可用编号：%s"
                        % "、".join(sorted(expected)))
    for rule in rules:
        lower, upper = rule.get("min"), rule.get("max")
        if lower is None and upper is None:
            raise ToolError("E_NOGATE", "数字判据 %s 至少要有一侧阈值" % rule["id"])
        if lower is not None and upper is not None and lower > upper:
            raise ToolError("E_NOGATE", "数字判据 %s 的区间上下界颠倒" % rule["id"])
        bounds = [bound for bound in (lower, upper) if bound is not None]
        if any(bound < 0 for bound in bounds):
            raise ToolError("E_NOGATE", "数字判据 %s 的阈值须为非负数" % rule["id"])
        metric = rule["metric"]
        if metric in SAMPLE_METRICS | {"active_fraction"} and any(bound > 1 for bound in bounds):
            raise ToolError("E_NOGATE", "%s 阈值用 0 到 1 的小数" % metric)
        if metric not in SAMPLE_METRICS and "min_samples" in rule:
            raise ToolError("E_NOGATE", "min_samples 适用于预报或成功率判据")
        if metric not in FORECAST_METRICS and "probability_threshold" in rule:
            raise ToolError("E_NOGATE", "probability_threshold 适用于预报判据")
        if metric == "brier" and "probability_threshold" in rule:
            raise ToolError("E_NOGATE", "Brier 分数直接使用概率，无需 probability_threshold")


def _observations(data, event_gap_tolerance):
    errors = validate(data, MEASUREMENT_DATA, "$.measurement_data")
    if errors:
        raise SchemaError(errors)
    duration = data.get("duration_seconds")
    events = data.get("event_seconds")
    intervals = data.get("active_intervals")
    if events is not None:
        if (duration is None or any(event > duration for event in events)
                or any(a >= b for a, b in zip(events, events[1:]))):
            raise ToolError("E_SCHEMA", "事件时间要严格递增，并处于已给出的观察窗口内")
    event_gap = None
    if events is not None:
        bounds = [0, *events, duration]
        event_gap = max(right - left for left, right in zip(bounds, bounds[1:]))
    active = interval_gap = None
    if intervals is not None:
        end = active = interval_gap = 0.0
        if duration is None:
            raise ToolError("E_SCHEMA", "有活动区间时必须声明观察窗口")
        for low, high in intervals:
            if low < end or low >= high or high > duration:
                raise ToolError("E_SCHEMA", "活动区间须按顺序排列、互不重叠，并处在观察窗口内")
            active += high - low
            interval_gap = max(interval_gap, low - end)
            end = high
        interval_gap = max(interval_gap, duration - end)
        if events:
            starts = [pair[0] for pair in intervals]
            for event in events:
                index = bisect_right(starts, event) - 1
                if index < 0 or event > intervals[index][1]:
                    raise ToolError("E_SCHEMA", "事件落在非活动时段，无法用活动时长算速率")
    if events is not None and intervals is not None:
        if event_gap_tolerance is not None:
            _check_event_coverage(bounds, intervals, event_gap_tolerance)
        elif active:
            # Without a declared cadence, a mixed stream cannot substantiate activity totals.
            active = None
    gaps = [gap for gap in (event_gap, interval_gap) if gap is not None]
    return duration, {
        "count": len(events) if events is not None else None,
        "active_rate_per_minute": len(events) * 60 / active if events is not None and active else None,
        "max_gap_seconds": max(gaps) if gaps else None,
        "active_fraction": active / duration if active is not None else None,
    }


def _check_event_coverage(event_bounds, intervals, tolerance):
    """Reject claimed activity that continues without a supporting event."""
    i = 0
    for start, end in zip(event_bounds, event_bounds[1:]):
        while i < len(intervals) and intervals[i][1] <= start:
            i += 1
        j = i
        covered = 0.0
        while j < len(intervals) and intervals[j][0] < end:
            low, high = intervals[j]
            covered += max(0, min(end, high) - max(start, low))
            if covered > tolerance + 1e-7:
                raise ToolError("E_SCHEMA", "事件流与活动区间矛盾：%g–%g 秒之间仍声称活动，"
                                "但无事件支持的活动时长超过 %g 秒" % (start, end, tolerance))
            if high > end:
                break
            j += 1
        i = j


def _forecast_score(rule, forecasts):
    metric = rule["metric"]
    if metric == "brier":
        observations = [(row["probability"] - int(row["observed"])) ** 2 for row in forecasts]
    else:
        threshold = rule.get("probability_threshold", 0.5)
        predicted = [(row["probability"] >= threshold, row["observed"]) for row in forecasts]
        if metric == "hit_rate":
            observations = [alarm for alarm, observed in predicted if observed]
        elif metric == "false_alarm_rate":
            observations = [alarm for alarm, observed in predicted if not observed]
        else:
            observations = [not observed for alarm, observed in predicted if alarm]
    size = len(observations)
    return (fmean(observations) if size >= rule.get("min_samples", 1) else None), size


def _criterion_samples(data, rules, field, metrics):
    ids = {rule["id"] for rule in rules if rule["metric"] in metrics}
    groups = data.get(field + "_by_criterion", {})
    unknown = groups.keys() - ids
    if unknown:
        raise ToolError("E_SCHEMA", "%s 包含未配置该类观测的判据：%s"
                        % (field, "、".join(sorted(unknown))))
    if field in data:
        if len(ids) != 1 or field + "_by_criterion" in data:
            raise ToolError("E_SCHEMA", "请用 %s_by_criterion 按判据编号分别提交样本" % field)
        return {next(iter(ids)): data[field]}
    return groups


def evaluate(rules, data, source):
    """Reported observations yield feedback. Registered artifacts may decide a gate."""
    tolerances = [rule["event_gap_tolerance_seconds"] for rule in rules
                  if "event_gap_tolerance_seconds" in rule]
    tolerances.extend(rule["max"] for rule in rules
                      if rule["metric"] == "max_gap_seconds" and "max" in rule)
    duration, values = _observations(data, min(tolerances) if tolerances else None)
    forecasts = _criterion_samples(data, rules, "forecasts", FORECAST_METRICS)
    errors = _criterion_samples(data, rules, "errors", ERROR_METRICS)
    trials = data.get("trials", {})
    unknown = set(trials) - {rule["id"] for rule in rules if rule["metric"] == "success_rate"}
    if unknown:
        raise ToolError("E_SCHEMA", "trials 含未配置成功率的判据：" + "、".join(sorted(unknown)))
    for cid, counts in trials.items():
        if counts["successes"] > counts["attempts"]:
            raise ToolError("E_SCHEMA", "%s 成功次数不能超过尝试次数" % cid)
    results = {}
    for rule in rules:
        metric = rule["metric"]
        sample_count = None
        if metric in FORECAST_METRICS:
            value, sample_count = _forecast_score(rule, forecasts.get(rule["id"], []))
        elif metric in ERROR_METRICS:
            absolute = [abs(item) for item in errors.get(rule["id"], [])]
            score = fmean if metric == "mean_abs_error" else max
            value = score(absolute) if absolute else None
        elif metric == "success_rate":
            counts = trials.get(rule["id"], {})
            sample_count = counts.get("attempts", 0)
            value = counts["successes"] / sample_count if sample_count >= rule.get("min_samples", 1) else None
        else:
            value = values[metric]
        window = rule.get("window_seconds")
        if value is not None and not isfinite(value):
            value = None
        if window is not None and (duration is None or abs(window - duration) > 1e-7):
            value = None
        if value is None:
            status, note = "undecidable", "缺少所需观测、有效样本不足或窗口不匹配"
        else:
            lower, upper = rule.get("min"), rule.get("max")
            passed = ((lower is None or value >= lower or isclose(value, lower, abs_tol=1e-9))
                      and (upper is None or value <= upper or isclose(value, upper, abs_tol=1e-9)))
            status = "pass" if passed else "fail"
            note = "按输入观测复算 %s = %g" % (metric, value)
        results[rule["id"]] = {"status": status if source == "artifact" else "undecidable",
                               "calculated_status": status, "source": source, "metric": metric,
                               "value": value, "evidence": note}
        if sample_count is not None:
            results[rule["id"]]["sample_count"] = sample_count
        if metric == "success_rate" and rule["id"] in trials:
            results[rule["id"]]["successes"] = trials[rule["id"]]["successes"]
    return results
