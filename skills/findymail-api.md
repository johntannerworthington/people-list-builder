# Findymail: finding and checking addresses

Read this before step 3, and before you change how `emails.py` calls Findymail. Docs: https://app.findymail.com/docs/
Checked in November and December 2026.

- Base: `https://app.findymail.com`. Headers: `Authorization: Bearer <FINDYMAIL_API_KEY>`, `Content-Type: application/json`, `Accept: application/json`.

| What | Call | Body | Cost |
|---|---|---|---|
| Find an address | `POST /api/search/name` | `{"name": "Jane Roe", "domain": "acme.com"}` | 1 finder credit, only when it finds one |
| Check an address | `POST /api/verify` | `{"email": "info@acme.com"}` | 1 verifier credit, whatever the answer |
| Credits left | `GET /api/credits?type=finder` or `?type=verifier` | | free |

- The find answer looks like `{"contact": {"name": "...", "domain": "...", "email": "..."}}`. `contact` is null when it found nothing.
- The check answer looks like `{"email": "...", "verified": true, "provider": "Google"}`. Only true or false.
- Up to 300 requests can be open at once. A check takes a few seconds, because it asks the company's mail server.
- The smallest monthly plan we saw in December 2026 was $99 for 5,000 finder and 5,000 verifier credits.

| Code | Meaning | What the script does |
|---|---|---|
| 200 | Fine | Saves the answer |
| 401 / 403 | Wrong key | Stops |
| 402 / 423 | No credits, or the plan is paused | Stops. What was paid for is saved |
| 422 | The address or name has the wrong shape | Counts it as not working |
| 429 | Too many open at once | Waits and tries again |

## What to know

- **How a finder works.** It builds the likely addresses from the name (jane@, jroe@, jane.roe@) and finds out which one the mail server accepts. So it
  needs two right things: the person's name and the company's website. A wrong name in gives a wrong address out, or none.
- **Small companies use simple patterns.** We looked at 118,755 addresses of owners of US trades companies. 56 in 100 were only the
  first name (jane@), 20 in 100 the first letter and last name (jroe@), 9 in 100 both names (jane.roe@), 4 in 100 the first name and last letter.
- **Catch-all.** Some companies accept mail for every address, even ones that do not exist. Then a simple check cannot tell, and
  finders use other signals. Those addresses bounce more. A list with many of them deserves a second verifier.
- **A check proves the mailbox exists. It does not prove whose it is.** That is why the script only keeps an address on the company's
  own domain, or on one made of the company's name.
- Do not try to check addresses from your own computer by talking to mail servers. Home connections block the port, and the big providers treat it as abuse.
