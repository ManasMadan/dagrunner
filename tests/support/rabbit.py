"""Reaching a test broker from the outside: its management API and `rabbitmqctl`."""

import base64
import http.client
from urllib.parse import quote, unquote, urlsplit

from pydantic import TypeAdapter
from testcontainers.community.rabbitmq import RabbitMqContainer

HTTP_TIMEOUT_S = 10.0
STRING_KEYED = TypeAdapter(dict[str, object])


class RabbitManagement:
    """A small client for RabbitMQ's management API, to set up vhosts and read queues back."""

    def __init__(self, host: str, port: int, username: str, password: str) -> None:
        """Remember where the API is and how to log in."""
        self._host = host
        self._port = port
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}

    def request(self, method: str, path: str) -> bytes:
        """Send one request and return the body, failing on any status but 2xx."""
        connection = http.client.HTTPConnection(self._host, self._port, timeout=HTTP_TIMEOUT_S)
        try:
            connection.request(method, f"/api{path}", headers=self._headers)
            response = connection.getresponse()
            body = response.read()
        finally:
            connection.close()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"{method} {path} answered {response.status}: {body!r}")
        return body

    def queue(self, vhost: str, name: str) -> dict[str, object]:
        """Return a queue as the management API describes it."""
        path = f"/queues/{quote(vhost, safe='')}/{quote(name, safe='')}"
        return STRING_KEYED.validate_json(self.request("GET", path))


def vhost_of(url: str) -> str:
    """Read the vhost back out of an AMQP URL."""
    return unquote(urlsplit(url).path.removeprefix("/"))


def close_connections(rabbitmq: RabbitMqContainer, vhost: str) -> None:
    """Have the broker drop every client connection to one vhost, as a broker restart would."""
    exit_code, output = rabbitmq.exec(
        ["rabbitmqctl", "close_all_connections", "--vhost", vhost, "closed by a test"]
    )
    if exit_code != 0:
        raise RuntimeError(f"rabbitmqctl failed: {output!r}")
