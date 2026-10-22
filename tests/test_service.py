"""Test recommendation responses and model loading."""

import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from service import create_app, load_model, main


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "model.json"
        self.model = {
            "limit": 20,
            "popular_movies": ["popular+2000", "other+2001"],
            "recommendations": {"6": ["personal+2002", "other+2001"]},
        }
        self.write_model(self.model)

    def write_model(self, model):
        self.path.write_text(json.dumps(model), encoding="utf-8")

    def client(self):
        app = create_app(self.path)
        app.testing = True
        return app.test_client()

    def test_known_user_order_and_format(self):
        response = self.client().get("/recommend/6")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/plain")
        self.assertEqual(response.data, b"personal+2002,other+2001\n")
        self.assertEqual(response.headers["X-Model-SHA256"], hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_unknown_user_fallback(self):
        self.assertEqual(self.client().get("/recommend/999").data, b"popular+2000,other+2001\n")

    def test_health(self):
        response = self.client().get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"ok\n")

    def test_invalid_users(self):
        client = self.client()
        for user in ("abc", "-1", "1.2", "1%0A", "1%20", "١", "1" * 65):
            with self.subTest(user=user):
                self.assertEqual(client.get("/recommend/" + user).status_code, 400)

    def test_routes_and_methods(self):
        client = self.client()
        self.assertEqual(client.get("/recommend/").status_code, 404)
        self.assertEqual(client.get("/missing").status_code, 404)
        self.assertEqual(client.post("/recommend/6").status_code, 405)

    def test_cap_and_smaller_limits(self):
        for limit, expected in ((99, 20), (1, 1)):
            with self.subTest(limit=limit):
                self.model["limit"] = limit
                self.model["popular_movies"] = [f"movie+{n}" for n in range(30)]
                self.model["recommendations"]["6"] = [f"personal+{n}" for n in range(30)]
                self.write_model(self.model)
                client = self.client()
                for user in ("6", "999"):
                    self.assertEqual(len(client.get(f"/recommend/{user}").data.strip().split(b",")), expected)

    def test_default_limit_and_empty_user_mapping(self):
        del self.model["limit"]
        self.model["recommendations"] = {}
        self.write_model(self.model)
        self.assertEqual(self.client().get("/recommend/6").data, b"popular+2000,other+2001\n")

    def test_gzip(self):
        path = self.path.with_suffix(".json.gz")
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            json.dump(self.model, handle)
        self.assertEqual(create_app(path).test_client().get("/recommend/6").data, b"personal+2002,other+2001\n")

    def test_environment_model_path(self):
        with patch.dict(os.environ, {"MODEL_PATH": str(self.path)}):
            self.assertEqual(create_app().test_client().get("/health").status_code, 200)

    def test_cli_arguments(self):
        with patch("sys.argv", ["service.py", "--model", str(self.path), "--host", "127.0.0.1", "--port", "8083"]):
            with patch("service.create_app") as factory, patch("service.logging.basicConfig"):
                main()
        factory.assert_called_once_with(self.path)
        factory.return_value.run.assert_called_once_with(host="127.0.0.1", port=8083)

    def test_loaded_only_once(self):
        with patch("service.load_model", wraps=load_model) as loader:
            client = self.client()
            self.path.unlink()
            for _ in range(5):
                self.assertEqual(client.get("/recommend/6").status_code, 200)
                self.assertEqual(client.get("/recommend/999").status_code, 200)
            loader.assert_called_once()

    def test_missing_or_corrupt_artifact(self):
        with self.assertRaises(FileNotFoundError):
            create_app(self.path.parent / "missing.json")
        self.path.write_text("{broken")
        with self.assertRaises(json.JSONDecodeError):
            create_app(self.path)
        path = self.path.with_suffix(".gz")
        path.write_bytes(b"not gzip")
        with self.assertRaises(gzip.BadGzipFile):
            create_app(path)

    def test_invalid_schema(self):
        cases = [[], None, {"recommendations": {}}, {"popular_movies": ["x"]}]
        for limit in (0, -1, True, 1.5, "20", None):
            model = copy.deepcopy(self.model)
            model["limit"] = limit
            cases.append(model)
        for movies in ([], "movie", [None], [1], [""], ["a,b"], ["a\nb"], ["a b"], ["a/b"], ["a\\b"], ["a\x00b"], ["a\x7fb"], ["a", "a"]):
            for key in ("popular_movies", "recommendations"):
                model = copy.deepcopy(self.model)
                model[key] = movies if key == "popular_movies" else {"6": movies}
                cases.append(model)
        model = copy.deepcopy(self.model)
        model["recommendations"] = []
        cases.append(model)
        model = copy.deepcopy(self.model)
        model["recommendations"] = {"abc": ["movie"]}
        cases.append(model)
        for model in cases:
            with self.subTest(model=model):
                self.write_model(model)
                with self.assertRaises(ValueError):
                    create_app(self.path)

    def test_logs_do_not_include_user_or_recommendations(self):
        client = self.client()
        with self.assertLogs("service", level="INFO") as logs:
            client.get("/recommend/123456789")
        text = " ".join(logs.output)
        self.assertIn("fallback=True", text)
        self.assertIn("duration_ms=", text)
        self.assertNotIn("123456789", text)
        self.assertNotIn("popular+2000", text)


if __name__ == "__main__":
    unittest.main()
