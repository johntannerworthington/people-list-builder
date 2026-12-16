# Wiza: the second try

Read this before a run with `--wiza`. Docs: https://docs.wiza.co
Checked in December 2026.

- Start a lookup: `POST https://wiza.co/api/individual_reveals` with `Authorization: Bearer <WIZA_API_KEY>` and
  `{"individual_reveal": {"full_name": "Jane Roe", "domain": "acme.com"}, "enrichment_level": "partial", "email_options": {"accept_work": true, "accept_personal": false}}`
- Then ask `GET https://wiza.co/api/individual_reveals/<id>` every few seconds until `status` is `finished`. The addresses are in `emails`.
- **2 credits for each address it returns.** API credits were $0.025 each in December 2026, with a $50 minimum.

## What to know

- It looks for the person's profile, so it can return an address at **another company** the person is linked to. You still pay for it. `emails.py`
  puts them in the "look at" file. Try 50 owners first with `--wiza --wiza-limit 50`, look at that count, and decide if the rest is worth it.
- Our test: 50 owners in Houston that Findymail had missed. Wiza returned 13 addresses for 26 credits. 4 were on another domain. We ran the other 9 through
  Findymail's checker, and it passed 1. Two services can disagree about the same mailbox, so `emails.py` only keeps the ones that pass both.
- Run it second, only on the owners the first service missed.
