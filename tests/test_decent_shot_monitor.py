import contextlib
import io
import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import decent_shot_monitor as d


def shot(
    shot_id,
    seconds=11,
    kind="espresso",
    title="Contract",
    target=33.0,
):
    base = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    total_us = round(seconds * 1_000_000)
    measurements = []

    for i in range(11):
        stamp = (
            base + timedelta(microseconds=total_us * i // 10)
        ).isoformat()
        measurements.append({
            "machine": {
                "timestamp": stamp,
                "profileFrame": 0,
                "pressure": 5.0,
                "targetPressure": 0.0,
                "flow": 1.5,
                "targetFlow": 1.5,
                "groupTemperature": 88.0,
                "targetGroupTemperature": 88.0,
            },
            "scale": {
                "timestamp": stamp,
                "weight": i * 3.0,
                "weightFlow": 1.5,
            },
        })

    return {
        "id": shot_id,
        "timestamp": base.isoformat(),
        "stopReason": "targetWeight",
        "workflow": {
            "profile": {
                "title": title,
                "beverage_type": kind,
                "target_weight": target,
                "notes": "declared intent",
                "targetDoseWeight": 18.0,
                "grinderSetting": "not for analysis",
                "annotations": {"enjoyment": 100},
                "steps": [{
                    "name": "Extraction",
                    "pump": "flow",
                    "flow": 1.5,
                    "seconds": 60.0,
                    "temperature": 88.0,
                }],
            },
            "context": {
                "targetYield": target,
                "targetDoseWeight": 18.0,
            },
        },
        "measurements": measurements,
    }


class Client:
    def __init__(self, records=()):
        self.records = {
            record["id"]: record
            for record in records
        }
        self.order = [
            record["id"]
            for record in records
        ]
        self.not_modified = False
        self.failure = None

    def get(self, path, etag=None):
        if self.failure:
            raise self.failure
        if self.not_modified:
            return d.Response(304)

        if path.startswith("/api/v1/shots/"):
            shot_id = path.rsplit("/", 1)[1]
            return d.Response(200, self.records[shot_id])

        limit = int(
            re.search(r"limit=(\d+)", path).group(1)
        )
        items = [
            {
                "id": shot_id,
                "timestamp": self.records[shot_id]["timestamp"],
            }
            for shot_id in reversed(self.order[-limit:])
        ]
        return d.Response(
            200,
            {"items": items},
            '"etag"',
        )


def shot_ids(events):
    return [
        event["summary"]["shot_id"]
        for event in events
        if event["type"] == "shot"
    ]


class ShareContract(unittest.TestCase):
    def test_host_normalization_and_validation(self):
        self.assertEqual(
            "http://192.168.5.91:8080",
            d.normalize_rest_base("192.168.5.91"),
        )
        self.assertEqual(
            "https://decent.example:8443",
            d.normalize_rest_base(
                "https://decent.example:8443"
            ),
        )
        with self.assertRaises(ValueError):
            d.normalize_rest_base("localhost/api")

    def test_first_start_checkpoint_and_silent_304(self):
        client = Client([shot("old")])
        monitor = d.DecaidMonitor(client)

        self.assertEqual(
            [{
                "type": "ready",
                "checkpoint_id": "old",
                "checkpoint_empty": False,
                "resumed": False,
            }],
            monitor.start(),
        )

        client.not_modified = True
        self.assertEqual([], monitor.poll(1.0))

    def test_duration_boundary(self):
        short = d.DecaidMonitor(
            Client([shot("short", 9.99)])
        )
        short.start()
        self.assertEqual([], shot_ids(short.poll(1.0)))

        ten = d.DecaidMonitor(
            Client([shot("ten", 10.0)])
        )
        self.assertEqual(
            ["ten"],
            shot_ids(ten.start(resume_empty=True)),
        )

    def test_resume_checkpoint_analyzes_only_new_records(self):
        monitor = d.DecaidMonitor(
            Client([shot("old"), shot("new")])
        )
        events = monitor.start(resume_from="old")

        self.assertEqual(["new"], shot_ids(events))
        self.assertEqual(
            "new",
            events[0]["checkpoint_id"],
        )
        self.assertTrue(events[0]["resumed"])

    def test_resume_same_checkpoint_does_not_duplicate(self):
        monitor = d.DecaidMonitor(
            Client([shot("old")])
        )
        events = monitor.start(resume_from="old")
        self.assertEqual([], shot_ids(events))

    def test_resume_empty_catches_up_in_order(self):
        monitor = d.DecaidMonitor(
            Client([shot("a"), shot("b")])
        )
        events = monitor.start(resume_empty=True)
        self.assertEqual(["a", "b"], shot_ids(events))

    def test_resume_gap_requests_catchup(self):
        monitor = d.DecaidMonitor(
            Client([
                shot(str(index))
                for index in range(8)
            ])
        )
        events = monitor.start(resume_from="0")

        self.assertIn(
            "catchup_required",
            [event["type"] for event in events],
        )
        self.assertEqual([], shot_ids(events))

        empty = d.DecaidMonitor(
            Client([
                shot(str(index))
                for index in range(6)
            ])
        )
        events = empty.start(resume_empty=True)
        self.assertIn(
            "catchup_required",
            [event["type"] for event in events],
        )

    def test_profile_cache_and_changed_target(self):
        monitor = d.DecaidMonitor(
            Client([
                shot("a"),
                shot("b"),
                shot("c", target=34.0),
            ])
        )
        events = monitor.start(resume_empty=True)
        summaries = [
            event["summary"]
            for event in events
            if event["type"] == "shot"
        ]

        self.assertEqual(
            [True, False, True],
            [
                summary["profile_included"]
                for summary in summaries
            ],
        )
        self.assertNotEqual(
            summaries[0]["intent_hash"],
            summaries[2]["intent_hash"],
        )

    def test_type_filter(self):
        monitor = d.DecaidMonitor(
            Client([
                shot("coffee"),
                shot("clean", kind="cleaning"),
                shot("tea", kind="pourover"),
            ])
        )
        events = monitor.start(resume_empty=True)
        self.assertEqual(
            ["coffee", "tea"],
            shot_ids(events),
        )

    def test_summary_excludes_fields_and_marks_notes(self):
        record = shot("safe")
        record["workflow"]["profile"]["notes"] = "x" * 2001
        record["createdAt"] = "2026-11-29T00:00:00+00:00"

        result = d.summarize_shot(record)
        encoded = json.dumps(result)

        for field in (
            "targetDoseWeight",
            "grinderSetting",
            "annotations",
            "enjoyment",
        ):
            self.assertNotIn(field, encoded)

        self.assertTrue(
            result["profile"]["notes_truncated"]
        )
        self.assertEqual(
            2000,
            len(result["profile"]["notes"]),
        )
        self.assertEqual(11.0, result["duration_s"])

    def test_failure_notification_and_recovery(self):
        client = Client([shot("old")])
        monitor = d.DecaidMonitor(client)
        monitor.start()

        client.failure = d.TransportError("offline")
        self.assertEqual([], monitor.poll(100.0))
        self.assertEqual(
            ["connection_lost"],
            [
                event["type"]
                for event in monitor.poll(130.0)
            ],
        )
        self.assertEqual([], monitor.poll(160.0))

        client.failure = None
        client.not_modified = True
        self.assertEqual(
            ["connection_recovered"],
            [
                event["type"]
                for event in monitor.poll(161.0)
            ],
        )

    def test_main_forwards_resume_and_emits_ready(self):
        seen = {}

        class FakeMonitor:
            def __init__(self, *args):
                self.retry_delay = 0.1

            def start(
                self,
                resume_from=None,
                resume_empty=False,
            ):
                seen.update(
                    resume_from=resume_from,
                    resume_empty=resume_empty,
                )
                return [{
                    "type": "ready",
                    "checkpoint_id": resume_from,
                    "checkpoint_empty": resume_empty,
                    "resumed": True,
                }]

            def poll(self, now):
                raise KeyboardInterrupt

        original = d.DecaidMonitor
        d.DecaidMonitor = FakeMonitor
        output = io.StringIO()

        try:
            with contextlib.redirect_stdout(output):
                code = d.main([
                    "--rest-base",
                    "localhost",
                    "--resume-from",
                    "old",
                ])
        finally:
            d.DecaidMonitor = original

        self.assertEqual(0, code)
        self.assertEqual("old", seen["resume_from"])
        self.assertEqual(
            "ready",
            json.loads(output.getvalue())["type"],
        )


if __name__ == "__main__":
    unittest.main()
