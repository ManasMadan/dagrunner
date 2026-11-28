# core/broker

How a run reaches a worker. Postgres decides what happens to a run; the queue only wakes a
worker up, so a message carries the run ID and nothing else (`{"run_id": "<uuid>"}`). A
duplicate or stale message is harmless because the claim in Postgres refuses it.

The rest of the platform talks to the queue through three protocols in `protocols/`:

- `Producer.publish(queue, message, traceparent=None)` publishes one message and raises
  `PublishFailed` if the broker does not take it. `depth(queue)` counts the messages ready on a
  queue, not the ones a worker holds. A producer must be safe to share between threads.
- `Consumer.receive(timeout_s)` returns the next `Delivery` or `None`; `ack`, `reject` (back
  onto the queue), `keepalive` and `close` answer for it.
- `DeadLetterConsumer.receive(timeout_s)` returns the next `DeadLetter` off `runs.dead` or
  `None`; `ack` and `close` answer for it.

`dto/` holds the values the protocols pass: `RunMessage(run_id)`,
`Delivery(tag, message, traceparent, redelivered)` and `DeadLetter(tag, run_id, queue, reason)`.
They are plain dataclasses, so code that only talks to the protocols never loads pika. `queue_names.py` names the queues:
`queue_for_pool(pool)` is `runs.<pool>`, refusing a pool called `dead`, and `DEAD_QUEUE` is
`runs.dead`; the dispatch module's `PoolRouter` and the topology both use it. `errors/` holds
`BrokerError` and under it `PublishFailed`, `BrokerUnavailable` and `MalformedMessage`.

Importing `core.broker` gives those names and loads no pika. The RabbitMQ adapters below sit as
flat files and are imported by their path (`core.broker.rabbit_client`, ...).

## The RabbitMQ adapter

The adapter files are the one place that imports pika, and no pika exception leaves them: every
failure is a `BrokerError`.

- `RabbitClient(url)` (`rabbit_client.py`) is internal to the adapter: the producer, the
  consumer, the topology and the apps that build them use it, and nothing else should. It is
  one blocking connection with one channel in publisher-confirm mode, and it narrows what pika
  hands back. Every call holds a lock, because pika is not thread-safe. A blocking connection
  only sends heartbeats while one of its calls runs, so the broker drops a producer that sits
  idle; `publish` and `depth` reopen the connection and try once more when it was lost.
  `depth` on a missing queue raises `BrokerError` at once, since a retry would get the same
  answer, and the next call reopens the channel the broker closed. A consumer's connection is
  not reopened, because its subscription and delivery tags die with it: `receive`,
  `keepalive`, `ack` and `reject` raise `BrokerUnavailable` and the worker starts over.
  `close` is safe to call twice.
- `RabbitProducer(client)` (`rabbit_producer.py`) publishes persistent messages through the
  default exchange with `mandatory=True`, so a message no queue would take fails instead of
  vanishing. The W3C `traceparent` travels as a message header.
- `RabbitConsumer(client, queue)` (`rabbit_consumer.py`) consumes with a prefetch of one, so a
  worker never holds a run it is not working on. A body that is not a run message is rejected
  without requeue, which dead-letters it at once, and `receive` returns `None`. `reject` is
  `basic.reject` with requeue, because since RabbitMQ 4.3 a requeue through `basic.nack` no
  longer counts toward the delivery limit, and I checked that against the broker. A malformed
  body is logged as a warning with its delivery tag and first 200 bytes.
- `RabbitDeadLetterConsumer(client)` (`rabbit_dead_letter_consumer.py`) consumes `runs.dead`
  with a prefetch of one and never rejects, since that queue has nowhere further to send a
  message: a body that is not a run message comes out with no run ID. The queue and reason are
  RabbitMQ's `x-first-death-queue` and `x-first-death-reason` headers.
- `encode` and `decode` (`run_message_codec.py`) are the wire format of a `RunMessage`;
  `decode` refuses anything but exactly `{"run_id": "<uuid>"}` with `MalformedMessage`.
- `declare_topology(client, pools, delivery_limit, consumer_timeout_s)`
  (`declare_topology.py`) declares `runs.dead` and a durable quorum queue `runs.<pool>` per
  pool, with `x-delivery-limit`, `x-consumer-timeout` in milliseconds, and dead-lettering to
  `runs.dead` through the default exchange. Running it again changes nothing.

Two behaviours of RabbitMQ 4.4 the tests pin. A message rejected with requeue is delivered
`delivery_limit + 1` times and then dead-lettered, so with the default limit of 5 a message that
kills its worker before the claim six times ends up in `runs.dead`; a consumer that closes
holding the message counts the same as a reject. And dead-lettering from a quorum queue happens
a moment after the reject, not within it.

The consumer timeout must outlast the longest segment a worker runs, or the broker closes the
channel of a worker that is still busy. It is set per queue so it can differ by pool.

A quorum queue's arguments are fixed once it exists. Changing `delivery_limit` or
`consumer_timeout_s` after the queues are declared makes setup fail with `PRECONDITION_FAILED`;
delete the queue first, and its messages with it, then run setup again.

Run the integration tests with `make test-integration`. Each test gets a fresh vhost on one
broker for the session (`rabbit_url` in the root `conftest.py`); `tests/support/rabbit.py`
reaches the broker's management API and `rabbitmqctl`.

Extending it: another broker is another set of adapter files that implement `Producer` and
`Consumer`; nothing outside them and the apps that build them changes.
