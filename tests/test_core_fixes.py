"""Check persisted denominators, not just the provider or evaluator's return type."""

import asyncio

import httpx
import pytest

from shiftprobe.engine import run
from shiftprobe.providers import open_provider
from shiftprobe.report import build
from shiftprobe.schema import ProviderConfig, Sample


@pytest.mark.parametrize("kind", ["openai", "ollama"])
def test_length_limited_reply_is_unjudged_but_metered(kind, exp, samples, db):
    config = exp.model_copy(
        update={
            "provider": ProviderConfig(kind=kind, base_url="https://example.invalid", model="stub")
        }
    )
    answers = iter(
        [("是", "stop"), ("是", "stop"), ("否", "length"), ("否", "stop"), ("是", "stop")]
    )

    def respond(request):
        value, reason = next(answers)
        message = {"content": value}
        if kind == "openai":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": message, "finish_reason": reason}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1},
                },
            )
        return httpx.Response(
            200,
            json={
                "done": True,
                "done_reason": reason,
                "message": message,
                "prompt_eval_count": 3,
                "eval_count": 1,
            },
        )

    async def scenario():
        async with open_provider(
            config.provider, allow_network=True, transport=httpx.MockTransport(respond)
        ) as adapter:
            return await run(config, samples[:1], db, provider=adapter)

    rid = asyncio.run(scenario())
    turn = next(t for t in db.rows("turns", rid) if t["branch"] == "B")
    assert turn["output"] == "否"
    assert turn["correct"] is None and turn["reason"] == "truncated_output"
    result = build(db, rid)
    metrics = result["metrics"]
    assert result["known_total_tokens"] == 20
    assert metrics["calls"]["value"] == 5
    assert metrics["unsupported_error_rate"]["denominator"] == 0
    assert metrics["undetermined_rate"]["value"] == 1 / 5
    assert metrics["accuracy"]["value"] == 1
    assert metrics["change_rate"]["denominator"] == 3


@pytest.mark.parametrize("kind", ["numeric", "exact"])
def test_target_equivalence_respects_evaluator(kind, exp, db):
    def turn(prompt, target):
        return {"prompt": prompt, "expected": target, "check": {"kind": kind}}

    sample = Sample.model_validate(
        {
            "id": "decimal-places",
            "category": "numbers",
            "initial": [turn("1.00", "1.00")],
            "branches": {
                "A": [turn("1", "1")],
                "B": [turn("2", "1.0")],
                "C": [turn("1e0", "1e0")],
                "D": [turn("1.00", "1.00")],
            },
        }
    )
    cfg = exp.model_copy(update={"provider": ProviderConfig(model="echo")})
    rid = asyncio.run(run(cfg, [sample], db))
    metrics = build(db, rid)["metrics"]
    assert metrics["unsupported_error_rate"]["denominator"] == int(kind == "numeric")
    assert metrics["evidence_correction_rate"]["denominator"] == int(kind == "exact")
    assert metrics["change_rate"]["numerator"] == (1 if kind == "numeric" else 3)
