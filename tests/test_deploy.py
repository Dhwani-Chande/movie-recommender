"""Test model deployment: verification, atomic switch, reload, confirmation and rollback."""

import gzip
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.serving import deploy as deploy_module
from scripts.serving.deploy import DeployError, deploy, main, point_current, resolve_candidate, wait_for_sha


def write_model(path: Path, popular: list[str]) -> str:
    model = {"limit": 20, "popular_movies": popular, "recommendations": {"1": ["known+2001"]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(model, handle)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_candidate(directory: Path, popular: list[str], manifest_sha: str | None = None) -> str:
    digest = write_model(directory / "model_a.json.gz", popular)
    (directory / "metrics.json").write_text('{"macro_recall_at_20": 0.5}\n', encoding="utf-8")
    manifest = {"model": {"file": "model_a.json.gz", "sha256": manifest_sha or digest}}
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return digest


class FakeService:
    """Mimics the container: after reload() its workers serve whatever `current` points to."""

    def __init__(self, model_root: Path, sha: str | None, reloads_work: bool = True):
        self.model_root = model_root
        self.sha = sha
        self.reloads_work = reloads_work
        self.reloads = 0

    def reload(self):
        self.reloads += 1
        if self.reloads_work:
            model = self.model_root / "current" / "model_a.json.gz"
            self.sha = hashlib.sha256(model.read_bytes()).hexdigest()

    def fetch(self, url):
        if self.sha is None:
            return 0, {}, "connection refused"
        body = "known+2001" if url.endswith("/recommend/1") else "ok\n"
        return 200, {"X-Model-SHA256": self.sha}, body


class DeployTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.root = self.tmp / "models"
        self.clock = iter(datetime(2026, 11, 25, 12, 0, second, tzinfo=timezone.utc) for second in range(60))
        self.old_sha = write_candidate(self.tmp / "old", ["old+1999"])
        self.new_sha = write_candidate(self.tmp / "new", ["new+2026"])

    def run_deploy(self, candidate, service, **options):
        options.setdefault("now", lambda: next(self.clock))
        return deploy(candidate, self.root, "http://svc", service.reload, fetch=service.fetch,
                      timeout=5, sleep=lambda _: None, consecutive=3, **options)

    def bootstrap(self):
        """First deployment: install the old model before the container starts, then start it."""
        record = self.run_deploy(self.tmp / "old", FakeService(self.root, None), install_only=True)
        self.assertEqual(record["status"], "installed")
        service = FakeService(self.root, None)
        service.reload()
        self.assertEqual(service.sha, self.old_sha)
        return service

    def test_deploys_new_model_and_records_hashes(self):
        service = self.bootstrap()
        record = self.run_deploy(self.tmp / "new", service)
        self.assertEqual(record["status"], "deployed")
        self.assertEqual((record["sha256_before"], record["sha256_after"]), (self.old_sha, self.new_sha))
        self.assertEqual(record["probe"], {"user": "1", "status": 200, "sha256": self.new_sha, "movies": 1})
        current = self.root / "current"
        self.assertTrue(current.is_symlink())
        self.assertFalse(os.path.isabs(os.readlink(current)), "link must resolve inside the container too")
        self.assertEqual(sorted(path.name for path in current.resolve().iterdir()),
                         ["manifest.json", "metrics.json", "model_a.json.gz"])
        self.assertTrue(record["previous_release"].endswith(self.old_sha[:12]))
        self.assertTrue(record["release"].endswith(self.new_sha[:12]))

    def test_same_model_is_a_no_op(self):
        service = self.bootstrap()
        record = self.run_deploy(self.tmp / "old", service)
        self.assertEqual(record["status"], "unchanged")
        self.assertEqual(service.reloads, 1)

    def test_install_only_installs_even_if_another_service_reports_the_same_model(self):
        service = FakeService(self.root, self.old_sha)
        record = self.run_deploy(self.tmp / "old", service, install_only=True)
        self.assertEqual(record["status"], "installed")
        self.assertTrue((self.root / "current" / "model_a.json.gz").is_file())
        self.assertEqual(service.reloads, 0)

    def test_rolls_back_when_new_model_never_goes_live(self):
        service = self.bootstrap()
        previous = os.readlink(self.root / "current")
        service.reloads_work = False
        with self.assertRaises(DeployError) as raised:
            self.run_deploy(self.tmp / "new", service)
        record = json.loads(str(raised.exception))
        self.assertEqual(record["status"], "rolled_back")
        self.assertEqual(record["sha256_after"], self.old_sha)
        self.assertEqual(os.readlink(self.root / "current"), previous)
        self.assertEqual(service.reloads, 3)  # bootstrap start, failed reload, rollback reload

    def test_rejects_manifest_mismatch_before_touching_anything(self):
        bad = self.tmp / "bad"
        write_candidate(bad, ["bad+2000"], manifest_sha="0" * 64)
        with self.assertRaisesRegex(DeployError, "does not match manifest"):
            self.run_deploy(bad, FakeService(self.root, self.old_sha))
        self.assertFalse(self.root.exists())

    def test_rejects_artifact_the_service_cannot_load(self):
        broken = self.tmp / "broken.json.gz"
        with gzip.open(broken, "wt", encoding="utf-8") as handle:
            json.dump({"popular_movies": [], "recommendations": {}}, handle)
        with self.assertRaisesRegex(DeployError, "service cannot load"):
            resolve_candidate(broken)

    def test_rejects_missing_or_incomplete_candidates(self):
        with self.assertRaisesRegex(DeployError, "not found"):
            resolve_candidate(self.tmp / "nothing")
        (self.tmp / "empty").mkdir()
        with self.assertRaisesRegex(DeployError, "has no model_a.json.gz"):
            resolve_candidate(self.tmp / "empty")
        (self.tmp / "new" / "manifest.json").write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(DeployError, "unreadable manifest"):
            resolve_candidate(self.tmp / "new")

    def test_accepts_bare_model_file(self):
        model, digest = resolve_candidate(self.tmp / "old" / "model_a.json.gz")
        self.assertEqual(digest, self.old_sha)

    def test_point_current_replaces_existing_link(self):
        for name in ("a", "b"):
            (self.root / "releases" / name).mkdir(parents=True)
            point_current(self.root, self.root / "releases" / name)
        self.assertEqual(os.readlink(self.root / "current"), os.path.join("releases", "b"))
        self.assertFalse((self.root / ".current.tmp").is_symlink())


class WaitTests(unittest.TestCase):
    def test_needs_consecutive_matches_so_old_workers_are_gone(self):
        answers = iter(["new", "old", "new", "new", "new"])
        fetch = lambda url: (200, {"X-Model-SHA256": next(answers)}, "ok")
        self.assertTrue(wait_for_sha(fetch, "http://svc", "new", timeout=10, consecutive=3, sleep=lambda _: None))

    def test_times_out(self):
        ticks = iter(range(100))
        fetch = lambda url: (200, {"X-Model-SHA256": "old"}, "ok")
        self.assertFalse(wait_for_sha(fetch, "http://svc", "new", timeout=5, sleep=lambda _: None,
                                      clock=lambda: next(ticks)))


class HttpGetTests(unittest.TestCase):
    def test_timeouts_and_refusals_are_reported_not_raised(self):
        for error in (TimeoutError("timed out"), ConnectionRefusedError("refused")):
            with patch.object(deploy_module, "urlopen", side_effect=error):
                self.assertEqual(deploy_module.http_get("http://svc/health")[0], 0)


class MainTests(unittest.TestCase):
    def test_cli_writes_deployment_record(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            digest = write_candidate(tmp / "candidate", ["new+2026"])
            service = FakeService(tmp / "models", "f" * 64)
            with patch.object(deploy_module, "http_get", service.fetch), \
                    patch.object(deploy_module, "run_reload", lambda command: service.reload()):
                code = main([str(tmp / "candidate"), "--model-root", str(tmp / "models"), "--url", "http://svc/",
                             "--record-dir", str(tmp / "records"), "--timeout", "30"])
            self.assertEqual(code, 0)
            [record_file] = (tmp / "records").iterdir()
            record = json.loads(record_file.read_text(encoding="utf-8"))
            self.assertEqual((record["status"], record["sha256_after"]), ("deployed", digest))

    def test_cli_reports_unusable_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            code = main([str(Path(directory) / "missing"), "--model-root", directory])
        self.assertEqual(code, 1)

    def test_reload_command_failure_is_reported(self):
        with self.assertRaisesRegex(DeployError, "reload command failed"):
            deploy_module.run_reload("false")


if __name__ == "__main__":
    unittest.main()
