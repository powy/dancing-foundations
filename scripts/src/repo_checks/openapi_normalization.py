"""The canonical form in which two OpenAPI 3.1 documents are compared (ADR-0120, rule 6; CTR-R6)."""

from collections.abc import Mapping

type Json = Mapping[str, Json] | list[Json] | str | int | float | bool | None


def normalized_text(document: Mapping[str, Json]) -> str:
    """Return the document in its canonical form, as the text the comparison reads."""
    raise NotImplementedError
