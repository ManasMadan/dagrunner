"""A stand-in OTLP/HTTP collector on loopback, which accepts every export and notes its path."""

import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass
class Collector:
    """Where the collector listens, and the paths exports have come to."""

    url: str
    paths: set[str] = field(default_factory=set[str])


@contextmanager
def run_collector() -> Generator[Collector]:
    """Serve the collector on a free loopback port for the length of the block."""
    collector = Collector("")

    class Handler(BaseHTTPRequestHandler):
        """Answers every OTLP export with 200 and remembers the path it came to."""

        def do_POST(self) -> None:
            """Read the body, note the path, and accept."""
            self.rfile.read(int(self.headers["Content-Length"]))
            collector.paths.add(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Keep the test's output quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    collector.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield collector
    finally:
        server.shutdown()
        server.server_close()
