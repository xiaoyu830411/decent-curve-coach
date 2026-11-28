import argparse
import bisect
import hashlib
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse


def normalize_rest_base(value):
    raw = (value or "").strip()
    if not raw:
        raise ValueError("REST host 不能为空")
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("请输入有效 host/IP 或 http(s) URL")
    if (
        parsed.path not in ("", "/")
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("REST 地址不能包含路径、查询或 fragment")
    try:
        port = parsed.port or 8080
    except ValueError as exc:
        raise ValueError("端口无效") from exc
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    return "%s://%s:%s" % (parsed.scheme, host, port)


class Response:
    def __init__(self, status, body=None, etag=None):
        self.status = status
        self.body = body
        self.etag = etag


class TransportError(Exception):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class UrllibClient:
    def __init__(self, rest_base, timeout=10):
        self.rest_base = rest_base.rstrip("/")
        self.timeout = timeout

    def get(self, path, etag=None):
        headers = {"Accept": "application/json"}
        if etag:
            headers["If-None-Match"] = etag
        request = urllib.request.Request(
            self.rest_base + path,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
            ) as response:
                raw = response.read()
                body = json.loads(raw) if raw else None
                return Response(
                    response.status,
                    body,
                    response.headers.get("ETag"),
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return Response(304)
            retry = (
                exc.headers.get("Retry-After")
                if exc.headers
                else None
            )
            try:
                retry = float(retry) if retry is not None else None
            except ValueError:
                retry = None
            raise TransportError(
                "HTTP %s for %s" % (exc.code, path),
                retry,
            )
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
        ) as exc:
            raise TransportError(
                "%s: %s" % (type(exc).__name__, exc)
            )
        except json.JSONDecodeError:
            raise TransportError("非 JSON 响应: " + path)


def _num(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _round(value):
    return round(float(value), 3) if _num(value) else None


def _label(value, limit=200):
    return str(value)[:limit] if value is not None else None


def _time(value):
    if not isinstance(value, str):
        raise ValueError("时间戳缺失")
    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise ValueError("时间戳无效") from exc


def _profile_intent(record):
    workflow = record.get("workflow") or {}
    raw = workflow.get("profile") or {}
    context = workflow.get("context") or {}
    target = context.get("targetYield")

    canonical = json.dumps(
        {"profile": raw, "targetYield": target},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    notes = (
        raw.get("notes")
        if isinstance(raw.get("notes"), str)
        else ""
    )

    steps = []
    for source in raw.get("steps") or []:
        if not isinstance(source, dict):
            source = {}
        step = {
            key: source.get(key)
            for key in (
                "pump",
                "pressure",
                "flow",
                "transition",
                "seconds",
                "volume",
                "weight",
                "temperature",
                "sensor",
            )
            if key in source
        }
        step["name"] = _label(source.get("name"))

        exit_config = (
            source.get("exit")
            if isinstance(source.get("exit"), dict)
            else None
        )
        limiter = (
            source.get("limiter")
            if isinstance(source.get("limiter"), dict)
            else None
        )
        step["exit"] = (
            {
                key: exit_config.get(key)
                for key in ("type", "condition", "value")
            }
            if exit_config
            else None
        )
        step["limiter"] = (
            {
                key: limiter.get(key)
                for key in ("value", "range")
            }
            if limiter
            else None
        )
        steps.append(step)

    compact = {
        key: raw.get(key)
        for key in (
            "target_weight",
            "target_volume",
            "target_volume_count_start",
            "tank_temperature",
        )
    }
    compact.update({
        "title": _label(raw.get("title")),
        "author": _label(raw.get("author")),
        "version": _label(raw.get("version")),
        "beverage_type": (
            _label(raw.get("beverage_type"), 40)
            or "unknown"
        ),
        "notes": notes[:2000],
        "notes_truncated": len(notes) > 2000,
        "target_yield": target,
        "steps": steps,
    })
    return compact, digest, raw


def _machine_rows(record):
    rows = []
    for item in record.get("measurements", []):
        machine = (
            item.get("machine")
            if isinstance(item, dict)
            else None
        )
        if isinstance(machine, dict):
            rows.append((
                _time(machine.get("timestamp")),
                machine,
            ))
    if len(rows) < 2:
        raise ValueError("机器采样不足")
    try:
        if any(
            rows[i][0] > rows[i + 1][0]
            for i in range(len(rows) - 1)
        ):
            raise ValueError("机器时间戳非单调")
        duration = (
            rows[-1][0] - rows[0][0]
        ).total_seconds()
    except TypeError as exc:
        raise ValueError("机器时间戳时区混用") from exc
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("萃取时长无效")
    return rows


def _duration(record):
    rows = _machine_rows(record)
    return (rows[-1][0] - rows[0][0]).total_seconds()


def _scale_rows(record, start):
    rows = []
    ignored = 0
    for item in record.get("measurements", []):
        scale = (
            item.get("scale")
            if isinstance(item, dict)
            else None
        )
        if not isinstance(scale, dict):
            continue
        try:
            t = (
                _time(scale.get("timestamp")) - start
            ).total_seconds()
        except (ValueError, TypeError):
            ignored += 1
            continue
        rows.append((t, scale))
    rows.sort(key=lambda row: row[0])
    return rows, ignored


def _nearest(rows, target, tolerance):
    if not rows:
        return None
    times = [row[0] for row in rows]
    position = bisect.bisect_left(times, target)
    choices = [
        p for p in (position - 1, position)
        if 0 <= p < len(rows)
    ]
    if not choices:
        return None
    row = min(
        (rows[p] for p in choices),
        key=lambda item: abs(item[0] - target),
    )
    return (
        row
        if abs(row[0] - target) <= tolerance
        else None
    )


def _stats(rows, key):
    values = [
        row[1].get(key)
        for row in rows
        if _num(row[1].get(key))
    ]
    if not values:
        return None
    return [
        _round(min(values)),
        _round(statistics.median(values)),
        _round(max(values)),
    ]


def _anomalies(rows, start):
    relative = [
        (row[0] - start).total_seconds()
        for row in rows
    ]
    marks = {
        relative[i]
        for i in range(1, len(rows))
        if rows[i][1].get("profileFrame")
        != rows[i - 1][1].get("profileFrame")
    }
    candidates = []

    for series in ("pressure", "flow"):
        slopes = []
        for i in range(1, len(rows)):
            a = rows[i - 1][1].get(series)
            b = rows[i][1].get(series)
            dt = relative[i] - relative[i - 1]
            if (
                not _num(a)
                or not _num(b)
                or not 0 < dt <= 0.5
            ):
                continue
            t = relative[i]
            if (
                t < 0.5
                or any(abs(t - mark) <= 0.4 for mark in marks)
            ):
                continue
            slopes.append((t, (b - a) / dt))

        if len(slopes) < 5:
            continue
        values = [slope for _, slope in slopes]
        center = statistics.median(values)
        mad = statistics.median(
            abs(value - center) for value in values
        )
        if mad <= 0:
            continue

        for t, slope in slopes:
            score = abs(slope - center) / (1.4826 * mad)
            if score >= 8:
                candidates.append((score, series, t))

    picked = []
    for score, series, t in sorted(candidates, reverse=True):
        if any(
            series == old[1] and abs(t - old[2]) < 1.0
            for old in picked
        ):
            continue
        picked.append((score, series, t))
        if len(picked) == 3:
            break

    output = []
    for score, series, t in picked:
        points = []
        for row, rel in zip(rows, relative):
            if abs(rel - t) <= 0.75 and _num(row[1].get(series)):
                key = (
                    "targetPressure"
                    if series == "pressure"
                    else "targetFlow"
                )
                points.append([
                    _round(rel),
                    _round(row[1].get(series)),
                    _round(row[1].get(key)),
                ])
        output.append({
            "series": series,
            "t": _round(t),
            "robust_score": _round(min(score, 999)),
            "points": points,
        })
    return output


def _boundary_item(record, machine):
    for item in record.get("measurements", []):
        if (
            isinstance(item, dict)
            and item.get("machine") is machine
        ):
            return item
    return {}


def _transitions(
    record,
    rows,
    relative,
    indexes,
    steps,
    scales,
):
    output = []
    for group_index in range(len(indexes) - 1):
        frame, first, last = indexes[group_index]
        next_first = indexes[group_index + 1][1]
        step = (
            steps[frame]
            if (
                0 <= frame < len(steps)
                and isinstance(steps[frame], dict)
            )
            else {}
        )
        candidates = []

        exit_config = step.get("exit") or {}
        kind = exit_config.get("type")
        condition = exit_config.get("condition")
        threshold = exit_config.get("value")
        observed = rows[last][1].get(kind)
        following = rows[next_first][1].get(kind)

        if _num(threshold) and condition in ("over", "under"):
            values = [
                value
                for value in (observed, following)
                if _num(value)
            ]
            if any(
                value > threshold
                if condition == "over"
                else value < threshold
                for value in values
            ):
                candidates.append({
                    "kind": "exit",
                    "type": kind,
                    "condition": condition,
                    "value": threshold,
                    "observed": _round(observed),
                    "next_observed": _round(following),
                })

        seconds = step.get("seconds")
        elapsed = relative[next_first] - relative[first]
        if (
            _num(seconds)
            and seconds > 0
            and elapsed + 0.25 >= seconds
        ):
            candidates.append({
                "kind": "timeout",
                "configured_s": seconds,
                "elapsed_s": _round(elapsed),
            })

        item = _boundary_item(record, rows[last][1])

        configured = step.get("volume")
        actual = item.get("volume")
        if (
            _num(configured)
            and configured > 0
            and _num(actual)
            and actual >= configured
        ):
            candidates.append({
                "kind": "volume",
                "configured_ml": configured,
                "observed_ml": _round(actual),
            })

        configured = step.get("weight")
        actual = (item.get("scale") or {}).get("weight")
        if not _num(actual):
            near = _nearest(scales, relative[last], 0.35)
            actual = near[1].get("weight") if near else None
        if (
            _num(configured)
            and configured > 0
            and _num(actual)
            and actual >= configured
        ):
            candidates.append({
                "kind": "weight",
                "configured_g": configured,
                "observed_g": _round(actual),
            })

        output.append({
            "from_frame": frame,
            "to_frame": indexes[group_index + 1][0],
            "t": _round(relative[next_first]),
            "candidates": candidates,
        })
    return output


def summarize_shot(record, include_profile=True):
    profile, intent_hash, raw_profile = _profile_intent(record)
    rows = _machine_rows(record)
    start = rows[0][0]
    relative = [
        (row[0] - start).total_seconds()
        for row in rows
    ]
    duration = relative[-1]
    scales, ignored = _scale_rows(record, start)
    steps = raw_profile.get("steps") or []

    phases = []
    indexes = []
    for i, row in enumerate(rows):
        frame = row[1].get("profileFrame")
        if not isinstance(frame, int):
            frame = -1
        if not indexes or indexes[-1][0] != frame:
            indexes.append([frame, i, i])
        else:
            indexes[-1][2] = i

    series = (
        ("pressure", "pressure", "targetPressure"),
        ("flow", "flow", "targetFlow"),
        (
            "group_temperature",
            "groupTemperature",
            "targetGroupTemperature",
        ),
        (
            "mix_temperature",
            "mixTemperature",
            "targetMixTemperature",
        ),
    )

    for frame, first, last in indexes:
        group = rows[first:last + 1]
        step = (
            steps[frame]
            if (
                0 <= frame < len(steps)
                and isinstance(steps[frame], dict)
            )
            else {}
        )
        phase = {
            "frame": frame,
            "start_s": _round(relative[first]),
            "end_s": _round(relative[last]),
            "pump": step.get("pump"),
            "transition": step.get("transition"),
        }
        for output, actual, target in series:
            phase[output] = {
                "actual": _stats(group, actual),
                "target": _stats(group, target),
            }

        w0 = _nearest(scales, relative[first], 0.35)
        w1 = _nearest(scales, relative[last], 0.35)
        if (
            w0 and w1
            and _num(w0[1].get("weight"))
            and _num(w1[1].get("weight"))
        ):
            phase["weight_delta"] = _round(
                w1[1]["weight"] - w0[1]["weight"]
            )
        phases.append(phase)

    count = max(2, min(90, int(math.ceil(duration)) + 1))
    target_times = [
        duration * i / (count - 1)
        for i in range(count)
    ]
    machine_relative = list(
        zip(relative, [row[1] for row in rows])
    )
    curve = []

    for t in target_times:
        row = _nearest(machine_relative, t, 0.75)
        point = {"t": _round(t)}
        if row:
            machine = row[1]
            for output, source in (
                ("pressure", "pressure"),
                ("target_pressure", "targetPressure"),
                ("flow", "flow"),
                ("target_flow", "targetFlow"),
                ("group_temperature", "groupTemperature"),
                (
                    "target_group_temperature",
                    "targetGroupTemperature",
                ),
                ("mix_temperature", "mixTemperature"),
                (
                    "target_mix_temperature",
                    "targetMixTemperature",
                ),
            ):
                point[output] = _round(machine.get(source))

        scale = _nearest(scales, t, 0.35)
        point["weight"] = (
            _round(scale[1].get("weight"))
            if scale
            else None
        )
        point["weight_flow"] = (
            _round(scale[1].get("weightFlow"))
            if scale
            else None
        )
        curve.append(point)

    peaks = {}
    for key in ("pressure", "flow"):
        valid = [
            (row[1].get(key), relative[i])
            for i, row in enumerate(rows)
            if _num(row[1].get(key))
        ]
        if valid:
            value, t = max(valid)
            peaks[key + "_peak"] = {
                "t": _round(t),
                "value": _round(value),
            }
        else:
            peaks[key + "_peak"] = None

    first_gain = None
    if scales and _num(scales[0][1].get("weight")):
        initial = scales[0][1]["weight"]
        first_gain = next(
            (
                _round(t)
                for t, scale in scales
                if _num(scale.get("weight"))
                and scale["weight"] - initial >= 0.5
            ),
            None,
        )

    gaps = [
        relative[i + 1] - relative[i]
        for i in range(len(relative) - 1)
    ]
    missing = [
        label
        for label, _, key in series
        if not any(_num(row[1].get(key)) for row in rows)
    ]

    result = {
        "shot_id": record.get("id"),
        "beverage_type": profile["beverage_type"],
        "intent_hash": intent_hash,
        "profile_included": include_profile,
    }
    if include_profile:
        result["profile"] = profile

    result.update({
        "timestamp": record.get("timestamp"),
        "duration_s": _round(duration),
        "stop_reason": record.get("stopReason"),
        "data_quality": {
            "machine_samples": len(rows),
            "scale_samples": len(scales),
            "scale_present": bool(scales),
            "ignored_scale_samples": ignored,
            "machine_gaps_over_0_5s": sum(
                gap > 0.5 for gap in gaps
            ),
            "max_machine_gap_s": (
                _round(max(gaps)) if gaps else 0
            ),
            "missing_targets": missing,
            "units_note": (
                "bar, ml/s, C, g, g/s inferred from API "
                "observations; schema omits units"
            ),
        },
        "transition_candidates": _transitions(
            record,
            rows,
            relative,
            indexes,
            steps,
            scales,
        ),
        "phases": phases,
        "key_events": {
            "first_weight_gain_s": first_gain,
            **peaks,
        },
        "curve": curve,
        "anomaly_windows": _anomalies(rows, start),
    })
    return result


class DecaidMonitor:
    def __init__(self, client, poll_interval=2.0):
        self.client = client
        self.last_seen_id = None
        self.etag = None
        self.poll_interval = poll_interval
        self.empty_baseline = False
        self.failure_start = None
        self.failure_notified = False
        self.retry_delay = poll_interval
        self.seen_profiles = set()

    def _ready(self, resumed):
        return {
            "type": "ready",
            "checkpoint_id": self.last_seen_id,
            "checkpoint_empty": self.empty_baseline,
            "resumed": resumed,
        }

    def start(self, resume_from=None, resume_empty=False):
        resumed = resume_from is not None or resume_empty
        if resume_from is not None and resume_empty:
            raise ValueError("续接参数互斥")

        response = self.client.get(
            "/api/v1/shots?limit=1&order=desc"
        )
        items = (
            response.body.get("items", [])
            if response.body
            else []
        )
        latest = items[0].get("id") if items else None
        self.etag = response.etag

        if not resumed:
            self.last_seen_id = latest
            self.empty_baseline = latest is None
            return [self._ready(False)]

        if resume_empty:
            self.last_seen_id = None
            self.empty_baseline = True
            if latest is None:
                return [self._ready(True)]

            recent = self.client.get(
                "/api/v1/shots?limit=6&order=desc"
            ).body.get("items", [])

            if len(recent) >= 6:
                event = {
                    "type": "catchup_required",
                    "count_at_least": len(recent),
                    "previous_id": None,
                    "latest_id": latest,
                    "recent": [
                        {
                            "id": item.get("id"),
                            "timestamp": item.get("timestamp"),
                        }
                        for item in recent
                    ],
                }
                self.last_seen_id = latest
                self.empty_baseline = False
                return [self._ready(True), event]

            events = []
            for item in reversed(recent):
                events.extend(self._one(item["id"]))
            self.last_seen_id = latest
            self.empty_baseline = False
            return [self._ready(True)] + events

        self.last_seen_id = resume_from
        self.empty_baseline = False

        if latest is None:
            self.last_seen_id = None
            self.empty_baseline = True
            return [self._ready(True)]
        if latest == resume_from:
            return [self._ready(True)]

        recent = self.client.get(
            "/api/v1/shots?limit=6&order=desc"
        ).body.get("items", [])
        ids = [item.get("id") for item in recent]

        if resume_from not in ids:
            event = {
                "type": "catchup_required",
                "count_at_least": len(recent),
                "previous_id": resume_from,
                "latest_id": latest,
                "recent": [
                    {
                        "id": item.get("id"),
                        "timestamp": item.get("timestamp"),
                    }
                    for item in recent
                ],
            }
            self.last_seen_id = latest
            return [self._ready(True), event]

        events = []
        for item in reversed(recent[:ids.index(resume_from)]):
            events.extend(self._one(item["id"]))
        self.last_seen_id = latest
        return [self._ready(True)] + events

    def _failed(self, error, now):
        if self.failure_start is None:
            self.failure_start = now
        self.retry_delay = (
            error.retry_after or self.poll_interval
        )
        if (
            now - self.failure_start >= 30
            and not self.failure_notified
        ):
            self.failure_notified = True
            return [{
                "type": "connection_lost",
                "error": str(error),
            }]
        return []

    def _recovered(self):
        visible = self.failure_notified
        self.failure_start = None
        self.failure_notified = False
        self.retry_delay = self.poll_interval
        return (
            [{"type": "connection_recovered"}]
            if visible
            else []
        )

    def _one(self, shot_id):
        try:
            record = self.client.get(
                "/api/v1/shots/" + shot_id
            ).body
            if _duration(record) < 10.0:
                return []

            profile, intent_hash, _ = _profile_intent(record)
            if profile["beverage_type"] == "cleaning":
                return []

            include = intent_hash not in self.seen_profiles
            summary = summarize_shot(
                record,
                include_profile=include,
            )
            self.seen_profiles.add(intent_hash)
            return [{
                "type": "shot",
                "summary": summary,
            }]
        except (ValueError, TypeError, KeyError) as exc:
            return [{
                "type": "data_error",
                "shot_id": shot_id,
                "error": str(exc),
            }]

    def poll(self, now):
        try:
            response = self.client.get(
                "/api/v1/shots?limit=1&order=desc",
                self.etag,
            )
            recovered = self._recovered()

            if response.status == 304:
                return recovered

            items = (
                response.body.get("items", [])
                if response.body
                else []
            )
            latest = (
                items[0].get("id") if items else None
            )
            self.etag = response.etag

            if latest == self.last_seen_id:
                return recovered

            if latest is None:
                self.last_seen_id = None
                self.empty_baseline = True
                return recovered

            if self.empty_baseline:
                events = self._one(latest)
                self.last_seen_id = latest
                self.empty_baseline = False
                return recovered + events

            recent = self.client.get(
                "/api/v1/shots?limit=6&order=desc"
            ).body.get("items", [])
            ids = [item.get("id") for item in recent]

            if self.last_seen_id not in ids:
                event = {
                    "type": "catchup_required",
                    "count_at_least": len(recent),
                    "previous_id": self.last_seen_id,
                    "latest_id": latest,
                    "recent": [
                        {
                            "id": item.get("id"),
                            "timestamp": item.get("timestamp"),
                        }
                        for item in recent
                    ],
                }
                self.last_seen_id = latest
                return recovered + [event]

            events = []
            new_items = recent[:ids.index(self.last_seen_id)]
            for item in reversed(new_items):
                events.extend(self._one(item["id"]))
            self.last_seen_id = latest
            return recovered + events

        except TransportError as exc:
            return self._failed(exc, now)


def _emit(event):
    print(
        json.dumps(
            event,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        flush=True,
    )


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--rest-base")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
    )
    resume = parser.add_mutually_exclusive_group()
    resume.add_argument("--resume-from", metavar="SHOT_ID")
    resume.add_argument("--resume-empty", action="store_true")
    args = parser.parse_args(argv)

    raw = args.rest_base
    if not raw:
        if sys.stdin.isatty():
            raw = input(
                "Decent / Decaid REST API host 或 IP"
                "（默认端口 8080）: "
            )
        else:
            parser.error(
                "非交互运行必须提供 --rest-base"
            )

    try:
        base = normalize_rest_base(raw)
        if args.poll_interval < 0.5:
            raise ValueError(
                "轮询间隔不能小于 0.5 秒"
            )
        monitor = DecaidMonitor(
            UrllibClient(base),
            args.poll_interval,
        )
        for event in monitor.start(
            resume_from=args.resume_from,
            resume_empty=args.resume_empty,
        ):
            _emit(event)
    except (ValueError, TransportError) as exc:
        _emit({
            "type": "startup_error",
            "error": str(exc),
        })
        return 2

    while True:
        try:
            for event in monitor.poll(time.monotonic()):
                _emit(event)
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            _emit({
                "type": "fatal",
                "error": "%s: %s" % (
                    type(exc).__name__,
                    exc,
                ),
            })
            return 1

        try:
            time.sleep(max(0.1, monitor.retry_delay))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
