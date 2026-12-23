"""What the rest of the application uses of the webhooks (ADR-0003)."""

from app.platform.webhooks import tasks  # noqa: F401 - registers the processing task
from app.platform.webhooks.routes import WEBHOOK_PATH, router

__all__ = ["WEBHOOK_PATH", "router"]
