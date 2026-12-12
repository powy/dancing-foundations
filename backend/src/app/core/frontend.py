"""Serves the built frontend with the routing and caching rules of ADR-0082.

The router goes last in the application, so every API route, health check and documentation
page answers first. What reaches it is an address no route took, and it answers by kind:

- an address reserved to the backend (`/api`, the health checks, the documentation) is a `404`
  with the API's own body: never the page;
- a built file is sent, with the long cache when its name carries a fingerprint of its content;
- a missing file (an address under `assets/` or ending in an extension) is a real `404`, never
  cached;
- any other address is a page the frontend routes itself: it receives the HTML page.
"""

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

PAGE_METHODS = frozenset({"GET", "HEAD"})
ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
INDEX_FILE = "index.html"
ASSETS_FOLDER = "assets"

IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
REVALIDATE_CACHE = "no-cache"
NOT_FOUND_CACHE = "no-store"

# Vite writes `name-<8 characters of the content's hash>.ext` into `assets/`.
FINGERPRINTED_NAME = re.compile(r"^.+-[A-Za-z0-9_-]{8}(\.[A-Za-z0-9]+)+$")


class FrontendNotBuiltError(RuntimeError):
    """The folder of the built frontend has no page: serving it would answer 404 to everyone."""


def is_reserved(path: str, reserved_paths: frozenset[str]) -> bool:
    """Whether a request path (no leading slash) belongs to the backend."""
    return any(path == reserved or path.startswith(f"{reserved}/") for reserved in reserved_paths)


def is_fingerprinted(relative_path: str) -> bool:
    parts = relative_path.split("/")
    return parts[0] == ASSETS_FOLDER and FINGERPRINTED_NAME.match(parts[-1]) is not None


def wants_a_file(path: str) -> bool:
    """A built file has an extension or lives in `assets/`; any other address is a page."""
    last = path.rsplit("/", 1)[-1]
    return path.startswith(f"{ASSETS_FOLDER}/") or "." in last


def find_file(root: Path, path: str) -> Path | None:
    """The built file at `path` under `root`, or `None` for a missing one or a way out of `root`."""
    try:
        candidate = (root / path).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return None
    except ValueError, OSError:
        # A null byte or an over-long name: no such file.
        return None
    return candidate


def not_found() -> HTTPException:
    return HTTPException(status_code=404, headers={"Cache-Control": NOT_FOUND_CACHE})


def create_frontend_router(root: Path, reserved_paths: frozenset[str]) -> APIRouter:
    """The router for the built frontend in `root`; `reserved_paths` are the backend's own."""
    resolved_root = root.resolve()
    if not (resolved_root / INDEX_FILE).is_file():
        message = f"{resolved_root} has no {INDEX_FILE}: build the frontend first"
        raise FrontendNotBuiltError(message)
    router = APIRouter()

    # A plain function, so FastAPI runs it in a thread: it reads the disk (ADR-0009).
    @router.api_route("/{path:path}", methods=ALL_METHODS, include_in_schema=False)
    def serve_frontend(request: Request, path: str) -> Response:
        # `//api/x` reaches here as `/api/x`: it is the backend's address all the same.
        path = path.lstrip("/")
        if path == "api" or path.startswith("api/"):
            raise not_found()
        if is_reserved(path, reserved_paths):
            # A backend route that does not take this method: its own answer is a 405.
            raise HTTPException(status_code=405, headers={"Allow": "GET"})
        if request.method not in PAGE_METHODS:
            raise HTTPException(status_code=405, headers={"Allow": "GET, HEAD"})
        built_file = find_file(resolved_root, path) if path else None
        if built_file is not None:
            relative = built_file.relative_to(resolved_root).as_posix()
            cache = IMMUTABLE_CACHE if is_fingerprinted(relative) else REVALIDATE_CACHE
            return FileResponse(built_file, headers={"Cache-Control": cache})
        if wants_a_file(path):
            raise not_found()
        return FileResponse(resolved_root / INDEX_FILE, headers={"Cache-Control": REVALIDATE_CACHE})

    return router
