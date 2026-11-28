from modules.workflows import GraphShape


def test_the_hash_ignores_the_order_of_nodes_and_edges() -> None:
    edges = (("__start__", "a", False), ("a", "b", True), ("b", "__end__", False))
    first = GraphShape(nodes=("a", "b"), edges=edges, entry_nodes=("a",), input_schema=None)
    permuted = GraphShape(
        nodes=("b", "a"), edges=edges[::-1], entry_nodes=("a",), input_schema=None
    )
    assert permuted.graph_hash == first.graph_hash
    assert GraphShape(("a", "b"), edges[:2], ("a",), None).graph_hash != first.graph_hash
