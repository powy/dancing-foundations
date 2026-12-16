# password-reset

Sent when someone asks to reset the password of an account that can sign in with one (C02). It goes to the account's address, in the language the person was using, and carries the single-use link of the reset page. The link expires after the configured delay (30 minutes by default); `minutes` is that delay. For an address with no such account nothing is sent, and the request answers the same words.

Link: {public_url}/reset-password#token={token}

- "Reset your password for %(application)s" | values: application
- "Someone asked to reset the password of your account. Open this link to choose a new one:" | values: none
- "The link can be used once and expires in %(minutes)d minutes." | values: minutes
- "If you did not ask for this, ignore this email: your password does not change without the link." | values: none
