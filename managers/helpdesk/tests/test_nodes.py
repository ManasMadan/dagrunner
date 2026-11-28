import pytest
from pydantic import TypeAdapter

from managers.helpdesk.graph import build
from managers.helpdesk.tests.support import (
    QUESTION,
    RUN,
    Crashed,
    Delivery,
    binding,
    compiled,
    thread,
)
from modules.graph.services.run_context import FAULT_EXIT_CODE
from modules.graph.services.segment_bound import segment_bound

STATE = TypeAdapter(dict[str, object])
DELIVERY = TypeAdapter(dict[str, object])


def test_a_crash_after_send_leaves_one_reply(helpdesk: list[Delivery]) -> None:
    """The reply reached the helpdesk, then the process died before send's result was saved.

    The next attempt posts again with the same key and gets the first delivery back, marked a
    duplicate, so the customer sees one reply.
    """
    graph, config = compiled(build), thread()
    crashing = binding(faults=frozenset({"helpdesk.send:after_send@1"}))
    with segment_bound(crashing), pytest.raises(Crashed) as caught:
        graph.invoke(QUESTION, config)
    assert caught.value.args == (FAULT_EXIT_CODE,)
    with segment_bound(binding(node_attempts={"send": 1})):
        final = STATE.validate_python(graph.invoke(None, config))
    [stored] = helpdesk
    assert stored.key == f"{RUN}:send"
    delivery = DELIVERY.validate_python(final["delivery"])
    assert (delivery["delivery_id"], delivery["duplicate"]) == (stored.delivery_id, True)
