# sign-up-confirmation

Sent when someone asks to create an account with an address that has none (C02). It goes to the normalized address, in the language the person was using, and carries the single-use link of the completion page. The link expires after the configured delay (24 hours by default); `hours` is that delay.

Link: {public_url}/signup/complete#token={token}

- "Confirm your email address for %(application)s" | values: application
- "Open this link to choose a password and finish creating your account:" | values: none
- "The link can be used once and expires in %(hours)d hours." | values: hours
- "If you did not ask for this, ignore this email: no account is created without the link." | values: none
