"""The frontend's configuration: `GET /api/config`, public and built from an explicit list (ADR-0082).

The answer is public: anyone can read it, signed in or not. It holds only what is written in
`PublicConfig`, filled by `build_public_config` from the flags marked for the frontend and the
enabled languages. Nothing is copied from the settings as a whole, so a secret added to them
later cannot reach this answer; a value joins it by a line here, in the model and in its test.
"""

from collections.abc import Iterable

from fastapi import Request, Response
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.flags import FLAGS, FlagDefinition

router = api_router()

# The answer changes with a deployment, not with a request: the browser may keep it but asks the
# server whether it is still current before using it.
REVALIDATE_CACHE = "no-cache"


class PublicConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    # Only the flags marked `frontend`, each with its value (ADR-0089).
    flags: dict[str, bool]
    # The language codes the application offers, in the configured order (ADR-0076).
    enabled_languages: tuple[str, ...]


def build_public_config(
    settings: Settings, definitions: Iterable[FlagDefinition] = FLAGS
) -> PublicConfig:
    return PublicConfig(
        flags={
            definition.name: definition.name in settings.enabled_flags
            for definition in definitions
            if definition.frontend
        },
        enabled_languages=settings.enabled_locales,
    )


@router.get("/api/config", operation_id="config_get")
async def get_public_config(request: Request, response: Response) -> PublicConfig:
    response.headers["Cache-Control"] = REVALIDATE_CACHE
    return build_public_config(request.app.state.settings)
