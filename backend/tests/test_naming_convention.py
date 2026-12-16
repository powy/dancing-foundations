"""The naming convention of constraints and indexes (CTR-R16, ADR-0121 rule 4).

The convention is set in the metadata, so no tool invents a name; the rules that refuse a wrong
name are proven here on faults made on purpose. The migrated database is checked in
`tests/database/test_constraint_names.py`.
"""

import pytest
import sqlalchemy as sa
from naming_rules import NamedObject, violations
from sqlalchemy.schema import CreateIndex, CreateTable

from app.core.database import NAMING_CONVENTION, Base


def sample_tables() -> sa.MetaData:
    """Two tables, one with composite keys: the case the convention exists for (ADR-0044)."""
    metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)
    sa.Table(
        "organizations",
        metadata,
        sa.Column("id", sa.Integer),
        sa.Column("slug", sa.Text),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "slug"),
    )
    sa.Table(
        "items",
        metadata,
        sa.Column("organization_id", sa.Integer),
        sa.Column("id", sa.Integer),
        sa.Column("name", sa.Text),
        sa.Column("code", sa.Text),
        sa.PrimaryKeyConstraint("organization_id", "id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "id"], ["organizations.id", "organizations.slug"]
        ),
        sa.UniqueConstraint("organization_id", "name"),
        sa.UniqueConstraint("organization_id", "code"),
        sa.CheckConstraint("name <> ''", name="name_is_not_empty"),
        sa.Index(None, "organization_id", "name"),
    )
    return metadata


@pytest.mark.req("CTR-R16")
def test_the_metadata_names_every_constraint_and_index_from_the_table_and_all_its_columns() -> None:
    items = sample_tables().tables["items"]

    sql = str(CreateTable(items))
    index_sql = str(CreateIndex(next(iter(items.indexes))))

    assert "CONSTRAINT pk_items PRIMARY KEY" in sql
    assert "CONSTRAINT fk_items_organization_id_id_organizations FOREIGN KEY" in sql
    # Two uniqueness rules per organization on one table do not collide.
    assert "CONSTRAINT uq_items_organization_id_name UNIQUE" in sql
    assert "CONSTRAINT uq_items_organization_id_code UNIQUE" in sql
    assert "CONSTRAINT ck_items_name_is_not_empty CHECK" in sql
    assert "CREATE INDEX ix_items_organization_id_name ON items" in index_sql


@pytest.mark.req("CTR-R16")
def test_the_convention_is_the_one_of_the_base_metadata() -> None:
    assert Base.metadata.naming_convention == NAMING_CONVENTION


@pytest.mark.req("CTR-R16")
def test_a_name_that_follows_the_convention_is_accepted() -> None:
    objects = [
        NamedObject("primary key", "pk_items", "items", ("organization_id", "id")),
        NamedObject(
            "unique", "uq_items_organization_id_name", "items", ("organization_id", "name")
        ),
        NamedObject(
            "foreign key",
            "fk_items_organization_id_organizations",
            "items",
            ("organization_id",),
            "organizations",
        ),
        NamedObject("check", "ck_items_name_is_not_empty", "items", ()),
        NamedObject("index", "ix_items_created_at", "items", ("created_at",)),
        NamedObject("index", "ix_items_lower_name", "items", (), on_plain_columns=False),
        NamedObject("unique index", "uq_items_lower_name", "items", (), on_plain_columns=False),
    ]

    assert violations(objects) == []


@pytest.mark.req("CTR-R16")
@pytest.mark.parametrize(
    "fault",
    [
        NamedObject("primary key", "items_pkey", "items", ("id",)),
        NamedObject("unique", "uq_items_name", "items", ("organization_id", "name")),
        NamedObject(
            "foreign key",
            "fk_items_organization_id",
            "items",
            ("organization_id",),
            "organizations",
        ),
        NamedObject("check", "name_is_not_empty", "items", ()),
        NamedObject("check", "ck_items_", "items", ()),
        NamedObject("index", "items_created_at_idx", "items", ("created_at",)),
        NamedObject("index", "ix_items_name", "items", ("organization_id", "name")),
        NamedObject("index", "idx_lower_name", "items", (), on_plain_columns=False),
        NamedObject("unique index", "ix_items_lower_name", "items", (), on_plain_columns=False),
        NamedObject("unique", "uq_items_" + "a" * 60, "items", ("a" * 60,)),
    ],
    ids=lambda fault: fault.name[:40],
)
def test_a_name_that_does_not_follow_the_convention_is_refused(fault: NamedObject) -> None:
    assert len(violations([fault])) == 1
