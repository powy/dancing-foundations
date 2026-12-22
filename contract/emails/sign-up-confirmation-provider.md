# sign-up-confirmation-provider

Sent when a person arrives through a sign-in provider with a verified address that has no account and a sign-in method no account holds (C02, ADR-0070 point 4). It goes to the normalized address the provider announced, in the application's first language, and carries the single-use link of the completion page; using it creates the account with that provider's sign-in method and no password. The link expires after the configured delay (24 hours by default); `hours` is that delay. An address that already has an account gets `account-exists` instead.

Link: {public_url}/signup/provider#token={token}

- "Confirm your email address for %(application)s" | values: application
- "Open this link to finish creating your account with your sign-in provider:" | values: none
- "The link can be used once and expires in %(hours)d hours." | values: hours
- "If you did not ask for this, ignore this email: no account is created without the link." | values: none
