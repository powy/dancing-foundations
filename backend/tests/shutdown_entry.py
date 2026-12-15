"""The application with two slow routes, started as the production entry point does.

The shutdown test runs this file as a real process (ADR-0080, point 8). It is the application
of `app.main` plus a route that stays busy for a while and a stream that never ends by itself,
served through `app.serve.serve`; with the argument `plain` it is served by uvicorn's
own `Server` instead, which is the same test with the override removed.
"""

import asyncio
import sys
from collections.abc import AsyncIterator

import uvicorn
from fastapi import Request
from fastapi.responses import PlainTextResponse, StreamingResponse

from app.core.config import load_settings
from app.main import create_app
from app.serve import build_config, serve

# Longer than the draining delay of the test, so the request is still in progress when the
# server stops accepting connections.
BUSY_SECONDS = 5.0

application = create_app(load_settings())


@application.get("/busy", operation_id="shutdown_busy")
async def busy() -> PlainTextResponse:
    await asyncio.sleep(BUSY_SECONDS)
    return PlainTextResponse("finished")


@application.get("/stream", operation_id="shutdown_stream")
async def stream(request: Request) -> StreamingResponse:
    shutdown_flag = request.app.state.shutdown_flag

    async def chunks() -> AsyncIterator[bytes]:
        # A stream is told to close when the shutdown flag is set (ADR-0080, point 1).
        while not shutdown_flag.shutting_down:
            yield b"tick\n"
            await asyncio.sleep(0.05)

    return StreamingResponse(chunks(), media_type="text/plain")


if __name__ == "__main__":
    if sys.argv[1:] == ["plain"]:
        uvicorn.Server(build_config(application, application.state.settings)).run()
    else:
        serve(application)
