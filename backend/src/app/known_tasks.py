"""Every module that registers a task with `register_task`, imported for that effect.

The worker imports this module to run the tasks. The operations command line imports it because
a task says itself whether an operator may retry its failed jobs (ADR-0219). A new module
with tasks is added here, so both know it.
"""

from app.platform.email import api as email_api  # noqa: F401 - registers the email sending task
from app.platform.files import api as files_api  # noqa: F401 - registers the file consistency tasks
from app.platform.webhooks import api as webhooks_api  # noqa: F401 - registers the event processing task
from app.workflows import (  # noqa: F401 - register the tasks of the workflows
    account_deletion,
    data_export,
    inactive_accounts,
)
