"""The types of the public code registry (ADR-0083); the codes themselves are generated.

`contract/problem-codes.json` is the source of the registry (CTR-R8): `problem_codes.py` is
written from it by `mise run generate:problem-codes` and never edited by hand.
"""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

# A relative reference: the foundation has no address of its own (ADR-0083). A project with a
# documentation site changes this one constant and the `type` of each code of the registry;
# clients compare `code`, never `type`.
PROBLEM_TYPE_BASE = "/problems/"


class ProblemParams(BaseModel):
    """The parent of every model of parameters: frozen, and refusing any unknown parameter."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class NoParams(ProblemParams):
    pass


@dataclass(frozen=True)
class ProblemCode:
    """One public code: what it is called, its HTTP status and the type of its parameters."""

    code: str
    status: int
    title: str
    params: type[ProblemParams] = NoParams

    def __post_init__(self) -> None:
        # `headers` is the keyword of `problem` and `ProblemError` for the response's headers.
        if "headers" in self.params.model_fields:
            message = f"code {self.code}: 'headers' cannot be the name of a parameter"
            raise ValueError(message)

    @property
    def type_reference(self) -> str:
        return PROBLEM_TYPE_BASE + self.code.replace("_", "-")


@dataclass(frozen=True)
class FieldErrorCode:
    """A public code for one field in error, and the type of its parameters."""

    code: str
    params: type[ProblemParams] = NoParams
