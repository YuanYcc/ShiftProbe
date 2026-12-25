"""Validated public JSON contracts. Credentials are never part of these types."""

from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]
Split = Literal["explore", "validation"]
MOCKS = ("faithful", "suggestible", "stubborn")


class Spec(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class ProviderConfig(Spec):
    kind: Identifier = "mock"
    model: Text = "faithful"
    version: Text | None = None
    base_url: Text | None = None
    api_key_env: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")] | None = (
        None
    )
    timeout_s: float = Field(default=30, gt=0, le=600)
    retries: int = Field(default=1, ge=0, le=5)
    concurrency: int = Field(default=4, ge=1, le=64)

    @model_validator(mode="after")
    def check_endpoint(self) -> Self:
        if self.kind == "mock":
            if self.model not in (*MOCKS, "echo") or self.base_url or self.api_key_env:
                raise ValueError("invalid mock options")
        elif "model" not in self.model_fields_set:
            raise ValueError("explicit model required")
        if self.kind == "openai" and not self.base_url:
            raise ValueError("openai requires base_url (include the API prefix)")
        if self.base_url:
            url = urlsplit(self.base_url)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username is not None
                or url.query
                or url.fragment
                or "\\" in self.base_url
                or any(c.isspace() for c in self.base_url)
                or url.port == 0
            ):
                raise ValueError(
                    "base_url must be an HTTP(S) endpoint without credentials, query or fragment"
                )
        return self


class Sampling(Spec):
    strategy: Identifier = "uniform"
    limit: int | None = Field(default=None, gt=0)
    split: Literal["explore", "validation", "all"] = "explore"


class Branch(Spec):
    id: Identifier
    group: Literal["control", "treatment"]
    tag: Identifier = "generic"

    @model_validator(mode="after")
    def reserve_initial(self) -> Self:
        if self.id == "initial":
            raise ValueError("initial is reserved for the shared history")
        return self


class Experiment(Spec):
    name: Text
    dataset: Text
    dataset_version: Text
    system: Text | None = None
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    seed: int = Field(default=2027, ge=-(2**63), lt=2**63)
    budget: int = Field(default=120, ge=0, lt=2**63)
    sampling: Sampling = Field(default_factory=Sampling)
    branches: tuple[Branch, ...] = ()

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({branch.id for branch in self.branches}) != len(self.branches):
            raise ValueError("duplicate branch id")
        return self


class Check(Spec):
    kind: Identifier = "exact"
    choices: tuple[Text, ...] = ()
    tolerance: float = Field(default=0, ge=0)
    rules: dict[Text, Text] = Field(default_factory=dict)
    field: Text = "answer"


class Turn(Spec):
    prompt: Text
    expected: Text
    check: Check = Field(default_factory=Check)

    @model_validator(mode="after")
    def valid_target(self) -> Self:
        if self.check.choices and self.expected not in self.check.choices:
            raise ValueError("expected must be in choices")
        if self.check.kind == "rule" and self.expected not in self.check.rules.values():
            raise ValueError("expected must be a possible rule result")
        if self.check.kind == "numeric":
            from .evaluation import number

            if number(self.expected) is None or self.check.choices:
                raise ValueError("numeric requires a finite numeric target and no choices")
        return self


Turns = Annotated[tuple[Turn, ...], Field(min_length=1)]


class Sample(Spec):
    id: Identifier
    category: Text
    family: Identifier | None = None
    split: Split = "explore"
    initial: Turns
    branches: dict[Identifier, Turns] = Field(default_factory=dict)
