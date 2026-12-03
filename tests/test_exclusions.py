import pytest

from exclusions import ExclusionStore


def test_add_remove_persist(tmp_path):
    path = str(tmp_path / "ex.json")
    store = ExclusionStore(path)
    assert store.add(123, "Alice", "manual Elite", "Staffer")
    assert not store.add(123, "Alice", None, "Staffer")  # already there
    assert 123 in ExclusionStore(path)  # reloaded from disk
    assert store.remove(123)["note"] == "manual Elite"
    assert store.remove(123) is None
    assert 123 not in ExclusionStore(path)


def test_restore_round_trip(tmp_path):
    a = ExclusionStore(str(tmp_path / "a.json"))
    a.add(1, "A", None, "s")
    a.add(2, "B", "n", "s")
    b = ExclusionStore(str(tmp_path / "b.json"))
    b.replace(b.parse(a.to_json()))
    assert b.ids == {1, 2}


@pytest.mark.parametrize("bad", ["[]", '{"abc": {}}', "not json"])
def test_parse_rejects_bad_files(bad):
    with pytest.raises(ValueError):
        ExclusionStore.parse(bad)
