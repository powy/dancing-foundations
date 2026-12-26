# reauthentication-code

Sent when the person signed in to an account that has no password asks for a code to confirm that it is them, before a sensitive change (C02, ADR-0070). It goes to the account's address, in the language the person was using. The code is 8 digits, in the text and never in the subject, which a locked screen may show; `minutes` is how long it can be used (10 by default). The link is the sign-in page's, for a person who did not ask for the code: it carries no token.

Link: {public_url}/sign-in

- "Your confirmation code for %(application)s" | values: application
- "Enter this code on the page that asked for it, to confirm that it is you: %(code)s" | values: code
- "If you did not ask for this code, someone may be using your account. Open this link, sign in and sign out everywhere:" | values: none
- "The code can be used once and expires in %(minutes)d minutes. Never give it to anyone." | values: minutes
