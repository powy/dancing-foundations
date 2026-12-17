"""What the features hold for an organization, deleted before the organization itself (C11).

A platform module cannot import a feature, so the application hands these over: the deletion of
an organization (its route) and the deletion of an account (its task, for the personal
organization and the teams the account alone belongs to) use the same list, in the same order.
"""

from app.features.items import attachments as items_attachments
from app.features.items import service as items_service
from app.platform.files import api as files
from app.platform.organizations import api as organizations

ORGANIZATION_CLEANUPS: tuple[organizations.OrganizationCleanup, ...] = (
    items_attachments.delete_attachments_of_organization,
    items_service.delete_items_of_organization,
    files.delete_files_of_organization,
)
