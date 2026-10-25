#!/usr/bin/env python3
"""Movie recommendation API."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

from flask import Flask, Response, g, request

LOGGER = logging.getLogger(__name__)
MAX_RECOMMENDATIONS = 20
DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "models/model_a/model_a_20261024.json.gz"


def load_model(model_path: Path) -> tuple[dict, str]:
    """Load and validate a model artifact."""
    if not model_path.is_file():
        raise FileNotFoundError(f"model file not found: {model_path}")
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    opener = gzip.open if model_path.suffix == ".gz" else open
    with opener(model_path, "rt", encoding="utf-8") as handle:
        model = json.load(handle)
    if not isinstance(model, dict):
        raise ValueError("model must be a JSON object")
    limit = model.get("limit", MAX_RECOMMENDATIONS)
    if type(limit) is not int or limit < 1:
        raise ValueError("model limit must be a positive integer")
    recommendations = model.get("recommendations")
    if not isinstance(recommendations, dict):
        raise ValueError("recommendations must be a user-to-movies object")

    def validate_movies(movies: object) -> None:
        if not isinstance(movies, list) or not movies:
            raise ValueError("movie lists must be nonempty lists")
        if any(
            not isinstance(movie, str)
            or not movie
            or any(char.isspace() or char in ",/\\" or ord(char) < 32 or ord(char) == 127 for char in movie)
            for movie in movies
        ):
            raise ValueError("movie IDs must be nonempty strings without whitespace, delimiters, or control characters")
        if len(set(movies)) != len(movies):
            raise ValueError("movie lists must not contain duplicate IDs")

    validate_movies(model.get("popular_movies"))
    for user_id, movies in recommendations.items():
        if not isinstance(user_id, str) or re.fullmatch(r"[0-9]+", user_id) is None:
            raise ValueError("model user IDs must be decimal strings")
        validate_movies(movies)
    return model, digest


def create_app(model_path: Path | str | None = None) -> Flask:
    started = time.perf_counter()
    path = Path(model_path) if model_path is not None else Path(os.environ.get("MODEL_PATH", DEFAULT_MODEL_PATH))
    model, digest = load_model(path)
    recommendations = model["recommendations"]
    fallback = model["popular_movies"]
    limit = min(model.get("limit", MAX_RECOMMENDATIONS), MAX_RECOMMENDATIONS)
    app = Flask(__name__)
    app.config["MODEL_SHA256"] = digest
    LOGGER.info("model_loaded sha256=%s users=%d load_ms=%.3f", digest, len(recommendations), (time.perf_counter() - started) * 1000)

    @app.before_request
    def start_request() -> None:
        g.started = time.perf_counter()

    @app.after_request
    def log_request(response: Response) -> Response:
        response.headers["X-Model-SHA256"] = digest
        LOGGER.info(
            "request endpoint=%s status=%d duration_ms=%.3f fallback=%s",
            request.endpoint or "unmatched", response.status_code,
            (time.perf_counter() - g.started) * 1000,
            getattr(g, "fallback", "n/a"),
        )
        return response

    @app.get("/recommend/<user_id>")
    def recommend(user_id: str) -> Response:
        if len(user_id) > 64 or re.fullmatch(r"[0-9]+", user_id) is None:
            return Response("invalid user ID\n", status=400, mimetype="text/plain")
        g.fallback = user_id not in recommendations
        result = recommendations.get(user_id, fallback)[:limit]
        return Response(",".join(result), mimetype="text/plain")

    @app.get("/health")
    def health() -> Response:
        return Response("ok\n", mimetype="text/plain")

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=None, help="Model artifact (or MODEL_PATH environment variable)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8082)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    create_app(args.model).run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
