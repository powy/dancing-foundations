# password-changed

Sent to the account's address once a password reset completes (C02, password reset point 4), in the language the person was using. It says the password changed and every session ended, and links to the sign-in page.

Link: {public_url}/sign-in

- "Your password for %(application)s changed" | values: application
- "The password of your account was changed, and you were signed out everywhere." | values: none
- "To sign in with the new password, open this link:" | values: none
- "If this was not you, reset your password again from the sign-in page and contact us." | values: none
