# inactivity-warning

Sent to the address of an account with no sign-in and no use for 2 years (C08, ADR-0079), once, in the language of the account's settings (the first language offered when it has none). It says when the account will be deleted, 30 days after the warning, and that signing in cancels it; `date` is that day, written `YYYY-MM-DD` in UTC. It is never sent to the only owner of an organization that has other members, whose account is never deleted this way.

Link: {public_url}/sign-in

- "Your account at %(application)s will be deleted if you do not sign in" | values: application
- "You have not used your account for a long time. It will be deleted on %(date)s, with the data tied to it, unless you sign in before then. To keep it, open this link and sign in:" | values: date
- "Signing in before that date cancels the deletion." | values: none
- "If you no longer need your account, you do not have to do anything." | values: none
