"""Ne jamais accepter une recherche Elasticsearch partielle."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from tracker import result_reader


@pytest.mark.parametrize("failure", ["timeout", "shard"])
def test_partial_search_is_retried(monkeypatch, failure):
    partial = {
        "timed_out": failure == "timeout",
        "_shards": {"failed": 1 if failure == "shard" else 0},
        "hits": {"total": {"value": 0, "relation": "eq"}, "hits": []},
    }
    complete = deepcopy(partial)
    complete["timed_out"] = False
    complete["_shards"]["failed"] = 0
    search = Mock(side_effect=[partial, complete])
    monkeypatch.setattr(result_reader, "search_results", search)
    monkeypatch.setattr(result_reader.time, "sleep", lambda delay: None)

    assert result_reader.read_indexed_lines("http://test", "upload", [1]) == set()
    assert search.call_count == 2


def test_persistent_failure_still_fails_after_three_attempts(monkeypatch):
    search = Mock(return_value={
        "timed_out": False, "_shards": {"failed": 1},
        "hits": {"total": {"value": 0, "relation": "eq"}, "hits": []},
    })
    monkeypatch.setattr(result_reader, "search_results", search)
    monkeypatch.setattr(result_reader.time, "sleep", lambda delay: None)

    with pytest.raises(result_reader.ResultReadError, match="incomplète"):
        result_reader.read_indexed_lines("http://test", "upload", [1])
    assert search.call_count == 3
