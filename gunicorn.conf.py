"""Gunicorn configuration for the recommendation service."""

import os

bind = os.environ.get("BIND", "0.0.0.0:8082")
workers = 2
worker_class = "gthread"
threads = 2
timeout = 30  # Worker liveness setting, NOT an 800-ms request deadline.
graceful_timeout = 30
# Close every connection after its response (sends "Connection: close"). With gunicorn's default 2 s
# keep-alive, the grader's pooled Java client reused connections the server had already closed, and
# 2-4% of requests per day failed with "java.net.SocketException: Connection reset" (data-20261123
# requests log). A new TCP connection per request costs about a millisecond on the course network.
keepalive = 0
errorlog = "-"
loglevel = "info"
capture_output = True
control_socket_disable = True
# Application logs record status/timing without user IDs or raw request paths.
accesslog = None


def when_ready(_server):
    """Keep the preloaded model out of garbage collection, so a full pass cannot stall a worker."""
    import gc

    gc.collect()
    gc.freeze()
