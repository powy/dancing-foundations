# account-exists

Sent instead of the sign-up link when someone asks to create an account with an address that already has one (C02). The sign-up request answers the same words in both cases, so this email is the only place the person learns the account exists. It offers to sign in, and mentions the password reset.

Link: {public_url}/sign-in

- "You already have an account at %(application)s" | values: application
- "Someone asked to create an account with this email address, but an account already exists." | values: none
- "To sign in, open this link:" | values: none
- "If you forgot your password, you can reset it from the sign-in page." | values: none
- "If this was not you, you can ignore this email." | values: none
