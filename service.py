#!/usr/bin/env python3
"""Flask service for Model B recommendations."""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from flask import Flask, Response


def create_app(model_path: Path) -> Flask:
    if not model_path.is_file():
        raise FileNotFoundError(f"model file not found: {model_path}")
    if model_path.suffix == ".gz":
        with gzip.open(model_path, "rt") as handle:
            model = json.load(handle)
    else:
        model = json.loads(model_path.read_text())
    recommendations = model.get("recommendations", {})
    fallback = model.get("popular_movies", [])
    limit = int(model.get("limit", 20))
    app = Flask(__name__)

    @app.get("/recommend/<user_id>")
    def recommend(user_id: str) -> Response:
        result = recommendations.get(user_id, fallback)[:limit]
        return Response(",".join(result) + "\n", mimetype="text/plain")

    @app.get("/health")
    def health() -> Response:
        return Response("ok\n", mimetype="text/plain")

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=Path("models/model_b.json.gz"))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8082)
    args = parser.parse_args()
    create_app(args.model).run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
