# account-deleted

Sent to the address the account had once its deletion is complete (C08), in the language chosen when the deletion was asked. It says the account and its data are gone, and links to the sign-up page. The address is read in the same transaction that anonymizes it, so the email is written once and still goes out after the account no longer holds it.

Link: {public_url}/signup

- "Your account at %(application)s was deleted" | values: application
- "Your account was deleted, and the data tied to it with it. You can no longer sign in with it." | values: none
- "To create a new account, open this link:" | values: none
- "If you did not ask for this, contact us now." | values: none
