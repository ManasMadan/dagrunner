"""One connection to RabbitMQ and one channel on it, behind the few calls dagrunner makes."""

import threading
from collections.abc import Callable

import pika
from pika.adapters.blocking_connection import BlockingChannel, BlockingConnection
from pika.exceptions import AMQPConnectionError, AMQPError, ChannelClosed, ChannelWrongStateError
from pika.spec import Basic, BasicProperties
from pydantic import TypeAdapter

from core.broker.errors.base_error import BrokerError
from core.broker.errors.broker_unavailable_error import BrokerUnavailable
from core.broker.errors.publish_failed_error import PublishFailed

type Headers = dict[str, str]
type OnMessage = Callable[[int, bool, Headers, bytes], None]
"""Called with a message's delivery tag, its redelivered flag, its string headers and body."""

# pika types a few frame fields as optional or Any; these parse them into what the broker sends.
HEADERS = TypeAdapter(dict[str, object])
INT = TypeAdapter(int)
# The errors after which a fresh connection and channel can succeed where the old ones failed.
LOST = (AMQPConnectionError, ChannelWrongStateError, ChannelClosed)
# A passive declare the broker answers by closing the channel names a queue that is missing
# (404); a fresh connection would get the same answer, so `depth` retries only a lost one. The
# closed channel is reopened by the next call that retries.
CONNECTION_LOST = (AMQPConnectionError, ChannelWrongStateError)


class RabbitClient:
    """A blocking connection with one channel in confirm mode, used by the adapter only.

    A blocking connection sends heartbeats only while one of its calls runs, so a producer
    that sits idle is dropped by the broker. `publish` and `depth` therefore reopen the
    connection and try once more when it was lost; `depth` on a missing queue fails at once.
    A consumer's connection is not reopened: its subscription and delivery tags die with the
    channel, so a lost connection surfaces as `BrokerUnavailable` and the worker starts over.
    No pika exception leaves this class.

    pika is not thread-safe, so every call holds a lock. It is reentrant because a message
    callback, which runs inside `process`, may reject its own message.
    """

    def __init__(self, url: str) -> None:
        """Connect and open a channel that waits for the broker to confirm each publish."""
        self._parameters = pika.URLParameters(url)
        self._lock = threading.RLock()
        self._connection, self._channel = self._run(self._open, "connecting")

    def declare_queue(self, name: str, arguments: dict[str, str | int]) -> None:
        """Declare a durable queue; declaring one that exists with the same arguments is a no-op."""
        self._run(
            lambda: self._channel.queue_declare(name, durable=True, arguments=dict(arguments)),
            f"declaring {name!r}",
        )

    def publish(self, queue: str, body: bytes, headers: Headers) -> None:
        """Publish a persistent message through the default exchange and wait for the confirm.

        It is `mandatory`, so a message no queue takes comes back as an error instead of
        vanishing. Any failure, after one reconnect, becomes `PublishFailed`.
        """
        properties = BasicProperties(
            delivery_mode=pika.DeliveryMode.Persistent, headers=dict(headers)
        )
        self._run(
            lambda: self._channel.basic_publish("", queue, body, properties, mandatory=True),
            f"publishing to {queue!r}",
            retry=LOST,
            error=PublishFailed,
        )

    def depth(self, queue: str) -> int:
        """Return how many messages are ready on a queue; a missing queue is a `BrokerError`."""
        frame = self._run(
            lambda: self._channel.queue_declare(queue, passive=True),
            f"reading the depth of {queue!r}",
            retry=CONNECTION_LOST,
            error=BrokerError,
        )
        return INT.validate_python(frame.method.message_count, strict=True)

    def consume(self, queue: str, on_message: OnMessage) -> None:
        """Start consuming `queue` one message at a time; `on_message` runs inside `process`."""

        def deliver(
            _channel: BlockingChannel,
            method: Basic.Deliver,
            properties: BasicProperties,
            body: bytes,
        ) -> None:
            on_message(
                INT.validate_python(method.delivery_tag, strict=True),
                method.redelivered,
                string_headers(properties.headers),
                body,
            )

        def start() -> None:
            self._channel.basic_qos(prefetch_count=1)
            self._channel.basic_consume(queue, deliver)

        self._run(start, f"consuming {queue!r}")

    def process(self, time_limit_s: float) -> None:
        """Service the connection for up to `time_limit_s`, returning early once a message runs."""
        self._run(lambda: self._connection.process_data_events(time_limit_s), "waiting")

    def ack(self, tag: int) -> None:
        """Acknowledge one delivery."""
        self._run(lambda: self._channel.basic_ack(tag), f"acking delivery {tag}")

    def reject(self, tag: int, *, requeue: bool) -> None:
        """Reject one delivery, back onto the queue or, without requeue, to its dead letters."""
        self._run(
            lambda: self._channel.basic_reject(tag, requeue=requeue), f"rejecting delivery {tag}"
        )

    def close(self) -> None:
        """Close the connection; unacked deliveries go back. Closing twice is fine."""
        self._run(self._close_if_open, "closing")

    def _run[T](
        self,
        action: Callable[[], T],
        doing: str,
        *,
        retry: tuple[type[AMQPError], ...] = (),
        error: type[BrokerError] = BrokerUnavailable,
    ) -> T:
        """Run one pika call under the lock and turn any pika error into a `BrokerError`.

        After one of the `retry` errors it reopens the connection and runs the call once more.
        """
        with self._lock:
            try:
                return self._with_one_reconnect(action, retry) if retry else action()
            except AMQPError as failure:
                raise error(f"{doing} failed: {failure!r}") from failure

    def _with_one_reconnect[T](
        self, action: Callable[[], T], lost: tuple[type[AMQPError], ...]
    ) -> T:
        """Run `action`; after one of the `lost` errors, reopen both and run it again."""
        try:
            return action()
        except lost:
            self._close_if_open()
            self._connection, self._channel = self._open()
            return action()

    def _open(self) -> tuple[BlockingConnection, BlockingChannel]:
        """Open a connection and a channel in confirm mode."""
        connection = pika.BlockingConnection(self._parameters)
        channel = connection.channel()
        channel.confirm_delivery()
        return connection, channel

    def _close_if_open(self) -> None:
        """Close the connection unless an earlier call already has.

        A connection the broker dropped without pika noticing yet raises as it closes; it is
        closed either way, which is all this asks for.
        """
        if self._connection.is_open:
            try:
                self._connection.close()
            except AMQPConnectionError:
                return


def string_headers(raw: object) -> Headers:
    """Keep the string-valued headers (dagrunner sets no other kind); `None` means no headers."""
    return {
        key: value
        for key, value in HEADERS.validate_python(raw or {}).items()
        if isinstance(value, str)
    }
