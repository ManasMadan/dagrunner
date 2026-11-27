"""The error a publish raises when the broker does not take the message."""

from core.broker.errors.base_error import BrokerError


class PublishFailed(BrokerError):
    """The broker did not take a message: no queue would route it, it was nacked, or the
    connection failed. The run stays `dispatched` and the scheduler's republish job retries it."""

    type = "publish_failed"
