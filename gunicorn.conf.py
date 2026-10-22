"""Gunicorn configuration for the recommendation service."""

import os

bind = os.environ.get("BIND", "0.0.0.0:8082")
workers = 2
worker_class = "gthread"
threads = 2
timeout = 30  # Worker liveness setting, NOT an 800-ms request deadline.
graceful_timeout = 30
errorlog = "-"
loglevel = "info"
capture_output = True
control_socket_disable = True
# Application logs record status/timing without user IDs or raw request paths.
accesslog = None
