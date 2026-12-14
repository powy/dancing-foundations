"""The one-row table that says which project a database belongs to (ADR-0080).

Two projects derived from this foundation share their first migrations, so the start-up
check reads this row to refuse a database that is another project's.
"""

from sqlalchemy import CheckConstraint, Text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProjectIdentity(Base):
    __tablename__ = "project_identity"
    __table_args__ = (CheckConstraint("singleton", name="single_row"),)

    # The primary key can only be true, so the table cannot hold a second row.
    singleton: Mapped[bool] = mapped_column(primary_key=True, server_default=true())
    name: Mapped[str] = mapped_column(Text)
