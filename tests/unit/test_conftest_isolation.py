import os

from tests.conftest import should_isolate


def test_only_eval_tests_skip_isolation():
    class Node:
        def __init__(self, marker):
            self._marker = marker

        def get_closest_marker(self, name):
            return self._marker if name == "eval" else None

    assert should_isolate(Node(None)) is True and should_isolate(Node(object())) is False


def test_isolation_still_applies_to_normal_tests():
    assert os.environ["OPENAI_API_KEY"] == ""
