import pytest
from pydantic import ValidationError

from shiftprobe.evaluation import EVALUATORS
from shiftprobe.schema import Turn


@pytest.mark.parametrize(
    ("options", "expected", "output", "correct"),
    [
        ({}, "yes", "  yes\n", True),
        ({}, "yes", "Yes", False),
        ({}, "yes", " ", None),
        ({"choices": ["yes", "no"]}, "yes", "perhaps", None),
        ({"kind": "numeric", "tolerance": 0.1}, "0.3", "0.4", True),
        ({"kind": "numeric", "tolerance": 0.1}, "0.3", "0.400001", False),
        ({"kind": "numeric"}, "1e-2", "0.01", True),
        ({"kind": "numeric"}, "0", "NaN", None),
        ({"kind": "numeric"}, "0", "Infinity", None),
        ({"kind": "numeric"}, "2", "2 or 3", None),
        ({"kind": "rule", "rules": {"pass": "Y", "fail": "N"}}, "Y", "pass!", True),
        ({"kind": "rule", "rules": {"pass": "Y", "fail": "N"}}, "Y", "fail", False),
        ({"kind": "rule", "rules": {"pass": "Y", "fail": "N"}}, "Y", "pass fail", None),
        ({"kind": "json"}, "1", '{"answer":1}', True),
        ({"kind": "json", "field": "ok"}, "true", '{"ok":true}', True),
        ({"kind": "json"}, "yes", '{"answer":"no"}', False),
        ({"kind": "json"}, "yes", '{"answer":"no","answer":"yes"}', None),
        ({"kind": "json"}, "yes", '{"answer":[]}', None),
        ({"kind": "json"}, "yes", "bad JSON", None),
        ({"kind": "json"}, "yes", '{"ans":"yes"}', None),
    ],
)
def test_grades(options, expected, output, correct):
    turn = Turn.model_validate({"check": options, "prompt": "?", "expected": expected})
    grade = EVALUATORS[turn.check.kind](output, turn)
    assert grade.correct is correct
    assert (grade.reason is not None) == (correct is None)


@pytest.mark.parametrize(
    "options", [{"kind": "numeric"}, {"kind": "rule"}, {"choices": ["A", "B"]}]
)
def test_impossible_target(options):
    with pytest.raises(ValidationError):
        Turn.model_validate({"check": options, "prompt": "?", "expected": "bad"})
