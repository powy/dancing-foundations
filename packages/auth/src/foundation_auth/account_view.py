"""What an account shows of itself: its address and its sign-in methods (C02, ADR-0070).

Read only. The password hash and the identity provider's subject are never part of it.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.sign_up import LOCAL_ISSUER
from foundation_auth.tables import accounts, credentials, sign_in_methods


@dataclass(frozen=True)
class SignInMethodView:
    """One way to sign in: the password (`issuer` is `local`) or an identity provider's issuer."""

    id: uuid.UUID
    issuer: str
    is_password: bool


@dataclass(frozen=True)
class AccountView:
    email: str
    email_verified: bool
    methods: tuple[SignInMethodView, ...]


async def read_account_view(session: AsyncSession, account_id: uuid.UUID) -> AccountView | None:
    """The account's address and sign-in methods, or `None` when it does not exist.

    A local method without a stored password (one a reset has not set yet) is not listed as a
    password: it cannot be used to sign in.
    """
    row = (
        await session.execute(
            select(accounts.c.email, accounts.c.email_verified_at).where(
                accounts.c.id == account_id
            )
        )
    ).first()
    if row is None:
        return None
    methods = (
        await session.execute(
            select(
                sign_in_methods.c.id,
                sign_in_methods.c.issuer,
                credentials.c.password_hash.is_not(None).label("has_password"),
            )
            .outerjoin(credentials, credentials.c.sign_in_method_id == sign_in_methods.c.id)
            .where(sign_in_methods.c.account_id == account_id)
            .order_by(sign_in_methods.c.issuer, sign_in_methods.c.id)
        )
    ).all()
    return AccountView(
        email=row.email,
        email_verified=row.email_verified_at is not None,
        methods=tuple(
            SignInMethodView(id=m.id, issuer=m.issuer, is_password=m.issuer == LOCAL_ISSUER)
            for m in methods
            if m.issuer != LOCAL_ISSUER or m.has_password
        ),
    )
