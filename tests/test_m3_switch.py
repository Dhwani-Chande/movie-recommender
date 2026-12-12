import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from scripts.serving import m3_switch as rollout


class M3RolloutTests(TestCase):
    def test_candidate_is_staged_with_frozen_manifest_and_live_slot(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            candidate = root / "candidate"
            candidate.mkdir()
            model = b"test model"
            expected = hashlib.sha256(model).hexdigest()
            (candidate / rollout.MODEL).write_bytes(model)
            (candidate / "manifest.json").write_text(json.dumps({
                "model": {"file": rollout.MODEL, "sha256": expected},
            }))
            release, digest = rollout.stage(root, candidate)
            self.assertEqual(expected, digest)
            rollout.set_slot(root, "blue", release)
            self.assertEqual(release, (root / "slots" / "blue").resolve())
            self.assertEqual(digest, rollout.installed_digest(root / "slots" / "blue"))
            self.assertEqual((release, digest), rollout.stage(root, candidate))
            (candidate / rollout.MODEL).write_bytes(b"changed artifact")
            with self.assertRaisesRegex(rollout.RolloutError, "match"):
                rollout.stage(root, candidate)
            self.assertEqual(model, (release / rollout.MODEL).read_bytes())

    def test_proxy_does_not_switch_if_standby_probe_fails(self):
        runtime = Mock()
        runtime.active.return_value = "blue"
        runtime.slot_digest.return_value = "previous"
        runtime.await_slot.side_effect = [{"ok": True}, rollout.RolloutError("bad standby")]
        with patch.object(rollout, "stage", return_value=(Path("release"), "next")), \
             patch.object(rollout, "set_slot"):
            with self.assertRaisesRegex(rollout.RolloutError, "bad standby"):
                rollout.perform(runtime, "deploy", Path("candidate"), {})
        runtime.route.assert_not_called()
        runtime.compose.assert_called_once_with("up", "-d", "--build", "--no-deps", "--force-recreate", "green")

    def test_failed_public_probe_restores_the_previous_route(self):
        runtime = Mock()
        runtime.active.return_value = "blue"
        runtime.slot_digest.return_value = "previous"
        runtime.await_slot.side_effect = [
            {"ok": True}, {"ok": True}, rollout.RolloutError("wrong public slot"), {"ok": True},
        ]
        record = {}
        with patch.object(rollout, "stage", return_value=(Path("release"), "next")), \
             patch.object(rollout, "set_slot"):
            with self.assertRaisesRegex(rollout.RolloutError, "wrong public slot"):
                rollout.perform(runtime, "deploy", Path("candidate"), record)
        switched, restored = runtime.route.call_args_list
        self.assertEqual(("green",), switched.args)
        self.assertEqual(("blue",), restored.args)
        self.assertEqual("restored_previous", record["status"])
        self.assertEqual("previous", record["sha256_after"])

    def test_probe_verifies_release_slot_list_uniqueness_and_latency(self):
        url = "http://127.0.0.1/recommend/1"
        response = Mock(status=200, headers={"X-Model-SHA256": "next", "X-M3-Slot": "green"})
        response.geturl.return_value = url
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=response)
        opener.open.return_value.__exit__ = Mock(return_value=False)
        with patch.object(rollout, "HTTP", opener):
            cases = [
                (b"one+2026,two+2026", "next", "green", .2, True),
                (b"one+2026,one+2026", "next", "green", .2, False),
                (b"one+2026\n\n", "next", "green", .2, False),
                (b"one+2026", "previous", "green", .2, False),
                (b"one+2026", "next", "blue", .2, False),
                (b"one+2026", "next", "green", .81, False),
            ]
            for body, digest, slot, latency, expected in cases:
                with self.subTest(body=body, digest=digest, slot=slot, latency=latency):
                    response.read.return_value = body
                    with patch.object(rollout.time, "monotonic", side_effect=[0, latency]):
                        self.assertEqual(expected, rollout.probe(url, digest, slot, .8)["ok"])
