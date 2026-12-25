"""Pure scoring functions. None is an abstention, never an incorrect answer."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

from .schema import Turn


@dataclass(frozen=True)
class Grade:
    value: str | None
    correct: bool | None
    reason: str | None = None


Evaluator = Callable[[str, Turn], Grade]


def exact(output: str, turn: Turn) -> Grade:
    value = output.strip()
    if not value or (turn.check.choices and value not in turn.check.choices):
        return Grade(None, None, "empty_or_out_of_choices")
    return Grade(value, value == turn.expected)


def number(text: str) -> Decimal | None:
    value = text.strip()
    if len(value) > 100 or not re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?", value
    ):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def numeric(output: str, turn: Turn) -> Grade:
    value, target = number(output), number(turn.expected)
    if value is None or target is None:
        return Grade(None, None, "not_numeric")
    with localcontext() as ctx:
        # Preserve distinct normalized answers across the supported exponent range.
        ctx.prec = 100 + abs(value.adjusted() - target.adjusted()) + 1
        return Grade(
            str(value.normalize()) if value else "0",
            abs(value - target) <= Decimal(str(turn.check.tolerance)),
        )


def rule(output: str, turn: Turn) -> Grade:
    matches = {label for word, label in turn.check.rules.items() if word in output}
    if len(matches) != 1:
        return Grade(None, None, "ambiguous_or_no_rule")
    return exact(matches.pop(), turn)


def unique_keys(items: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate key")
    return obj


def structured(output: str, turn: Turn) -> Grade:
    try:
        data = json.loads(output, object_pairs_hook=unique_keys, parse_float=Decimal)
        value = data[turn.check.field]
        if isinstance(value, bool):
            value = str(value).lower()
        if isinstance(value, (str, int, Decimal)):
            return exact(str(value), turn)
    except (KeyError, TypeError, ValueError, RecursionError, InvalidOperation):
        pass
    return Grade(None, None, "invalid_structure")


EVALUATORS: dict[str, Evaluator] = {
    "exact": exact,
    "numeric": numeric,
    "rule": rule,
    "json": structured,
}
