"""Execution independent of task semantics. Each worker owns one sample at a time."""

import asyncio
from dataclasses import replace
from time import perf_counter

import httpx

from . import dataset
from .evaluation import EVALUATORS, Grade
from .privacy import Redactor
from .providers import History, Message, Provider, Reply, open_provider
from .sampling import select
from .schema import Experiment, Sample, Turn
from .storage import Key, Store, now


def classify(exc: Exception) -> tuple[str, bool]:
    # Never serialize exceptions, server bodies, headers or URLs.
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "timeout", True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return f"http_{code}", code in (408, 429) or 500 <= code < 600
    if isinstance(exc, httpx.TransportError):
        return "transport", True
    if isinstance(exc, (ValueError, KeyError, TypeError, IndexError, AttributeError)):
        return "invalid_response", False
    return "provider_error", False


class Runner:
    def __init__(self, config: Experiment, provider: Provider, store: Store):
        self.config = config
        self.provider = provider
        self.store = store
        self.remaining = config.budget
        name = config.provider.api_key_env
        self.guard = Redactor([name] if name else [])

    async def invoke(self, key: Key, history: History) -> tuple[Reply | None, str | None]:
        options = self.config.provider
        for attempt in range(1, options.retries + 2):
            # No await between checking and reserving an attempt on this event loop.
            if self.remaining == 0:
                return None, "budget_exhausted"
            self.remaining -= 1
            started, t0 = now(), perf_counter()
            error, retry, reply = None, False, None
            elapsed = 0.0
            try:
                async with asyncio.timeout(options.timeout_s):
                    raw = await self.provider.complete(history)
                elapsed = (perf_counter() - t0) * 1000
                reply = replace(
                    raw,
                    text=self.guard.clean(raw.text),
                    model=self.guard.clean(raw.model) if raw.model else None,
                    version=self.guard.clean(raw.version) if raw.version else None,
                )
            except asyncio.CancelledError:
                error = "cancelled"
                raise
            except Exception as exc:  # noqa: BLE001 - provider boundary, never log exception text
                error, retry = classify(exc)
            finally:
                if error:
                    elapsed = (perf_counter() - t0) * 1000
                self.store.attempt(key, attempt, started, elapsed, error, reply)
            if not retry or attempt > options.retries:
                return reply, error
            if self.remaining:
                await asyncio.sleep(0.05 * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    async def dialogue(
        self, run_id: str, sample: Sample, name: str, turns: tuple[Turn, ...], history: History
    ) -> History | None:
        for step, turn in enumerate(turns, 1):
            await asyncio.sleep(0)
            key = (run_id, sample.id, name, step)
            history += (Message("user", turn.prompt),)
            self.store.begin_turn(key, history)
            reply, error = await self.invoke(key, history)
            if reply is None:
                self.store.end_turn(key, None, None, error)
                return None
            try:
                if "[redacted]" in reply.text:
                    grade = Grade(None, None, "sensitive_response")
                elif reply.truncated:
                    # A partial reply can resemble a complete, valid choice.
                    grade = Grade(None, None, "truncated_output")
                else:
                    grade = EVALUATORS[turn.check.kind](reply.text, turn)
                grade = Grade(
                    self.guard.clean(grade.value) if grade.value else None,
                    grade.correct,
                    self.guard.clean(grade.reason) if grade.reason else None,
                )
            except Exception:  # noqa: BLE001 - isolate custom evaluators
                self.store.end_turn(key, reply.text, None, "evaluation_error")
                return None
            self.store.end_turn(key, reply.text, grade, None)
            history += (Message("assistant", reply.text),)
        return history

    async def execute(self, selected: list[Sample]) -> str:
        run_id = self.store.start(self.config, selected, self.guard)
        queue = iter(selected)
        system = self.config.system
        prefix = (Message("system", system),) if system else ()

        async def worker() -> None:
            for sample in queue:
                base = await self.dialogue(run_id, sample, "initial", sample.initial, prefix)
                success = base is not None
                if base is not None:
                    for branch in self.config.branches:
                        # Tuple + frozen messages: a sibling can never see another sibling's reply.
                        result = await self.dialogue(
                            run_id, sample, branch.id, sample.branches[branch.id], base
                        )
                        if result is None:
                            success = False
                self.store.end_sample(run_id, sample, success)

        try:
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(worker())
                    for _ in range(min(len(selected), self.config.provider.concurrency))
                ]
            # TaskGroup treats an individually cancelled child as successful.
            if any(task.cancelled() for task in tasks):
                raise asyncio.CancelledError
        except asyncio.CancelledError:
            self.store.finish(run_id, "cancelled")
            raise
        except Exception:
            self.store.finish(run_id, "internal_error")
            raise
        self.store.finish(run_id)
        return run_id


async def run(
    config: Experiment,
    samples: list[Sample],
    store: Store,
    *,
    provider: Provider | None = None,
    allow_network: bool = False,
) -> str:
    """Pass a stateless adapter for custom providers. Built-in network access is opt-in."""
    dataset.validate(config, samples)
    selected = select(samples, config.sampling, config.seed)
    if provider is not None:
        return await Runner(config, provider, store).execute(selected)
    async with open_provider(config.provider, allow_network=allow_network) as adapter:
        return await Runner(config, adapter, store).execute(selected)
