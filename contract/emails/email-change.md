# email-change

Sent to the new address when a signed-in account, after a recent re-authentication, asks to change its email address (C02). It goes in the language the person was using and carries the single-use link of the confirmation page. The link expires after the configured delay (30 minutes by default); `minutes` is that delay. Nothing is sent for an address the account already has or another account has, and the request answers the same words.

Link: {public_url}/confirm-email#token={token}

- "Confirm your new email address for %(application)s" | values: application
- "Someone asked to change the email address of an account to this one. Open this link to confirm the change:" | values: none
- "The link can be used once and expires in %(minutes)d minutes." | values: minutes
- "If you did not ask for this, ignore this email: the address of the account does not change without the link." | values: none
