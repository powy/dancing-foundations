# invitation

Sent to the invited address when an owner or an admin invites it to an organization, and again each time the invitation is sent again (C11). It goes in the language the sender chose and carries the single-use link of the invitation page. The link expires after the configured delay (7 days by default); `days` is that delay, rounded up. The organization's name is in the text, never in the subject. Its last line is its own: the person has no account yet, so the footer of the other emails does not apply.

Link: {public_url}/invite#token={token}

- "You are invited to join an organization at %(application)s" | values: application
- "You were invited to join the organization %(organization)s. Open this link to see the invitation:" | values: organization
- "The link can be used once and expires in %(days)d days." | values: days
- "To accept, sign in with this email address, or create an account with it first. Nobody joins an organization without accepting." | values: none
- "If you do not know this organization, ignore this email." | values: none
- "You received this email because someone invited this address to an organization at %(application)s." | values: application
