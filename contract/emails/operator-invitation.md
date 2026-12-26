# operator-invitation

Sent to the address of a person invited as an operator of the backoffice, and again when the access of an operator is reset, which starts a new invitation (ADR-0116, BKO-R7). It goes in the operator's language and carries the single-use link of the enrollment page, at the backoffice's own address (`APP_BACKOFFICE_URL`), never the public one. The link expires after 24 hours; `hours` is that delay, rounded up. The email never holds the enrollment code, which the person who invites hands over another way. It says that the access is recorded (BKO-R23). Its last line is its own: an operator has no account, so the footer of the other emails does not apply.

Link: {backoffice_url}/invite#token={token}

- "You are invited to the backoffice of %(application)s" | values: application
- "You were invited to be an operator of %(application)s. Open this link to choose your password and set up your second factor:" | values: application
- "The link can be used once and expires in %(hours)d hours." | values: hours
- "The page also asks for an enrollment code. The person who invited you gives it to you another way: it is never sent by email." | values: none
- "Your access to the backoffice is recorded." | values: none
- "If you did not expect this invitation, ignore this email." | values: none
- "You received this email because someone invited this address to the backoffice of %(application)s." | values: application
