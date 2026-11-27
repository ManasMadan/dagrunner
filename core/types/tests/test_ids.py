from core.types import new_run_id


def test_a_run_id_is_a_uuid7_and_later_ones_sort_after() -> None:
    first, second = new_run_id(), new_run_id()
    assert (first.version, second.version) == (7, 7)
    assert first < second
