"""A minimal application that uses the authentication package alone (ADR-0073).

It provides what ADR-0072 says an application provides: the unit of work, the email port, one
extra sign-up field and a transactional extension that creates a personal organization with a
foreign key to the account. It is a test fixture, not a model for production: it has no CSRF
check, no rate limiting and no real email delivery, which are the application's business.
"""
