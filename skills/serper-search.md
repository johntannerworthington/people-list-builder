# Serper: asking Google who owns a company

Read this before step 2, and before you change how `search.py` calls Serper.
Measured in December 2026. Prices and limits change: when the person's account shows something different, their account is right.

## The call

- Address: `POST https://google.serper.dev/search`
- Headers: `X-API-KEY: <SERPER_API_KEY>` and `Content-Type: application/json`
- Body: `{"q": "who is the owner of Acme Heating in Houston, Texas", "gl": "us", "hl": "en", "autocorrect": false}`
- The answer: `organic` is the list of results, each with `title`, `link` and `snippet`. Sometimes there is an `answerBox` or a
  `knowledgeGraph` (the company card) as well. `search.py` reads all three.

## Cost and speed

- 1 credit for each search. Serper's page listed $1.00 per 1,000 credits on the smallest pack and $0.30 on the largest in December 2026.
  New accounts got 2,500 free credits.
- Requests a second: 50 on the smallest pack, up to 300. `SERPER_QPS` in `.env` sets it.

## Errors

| Answer | What it means | What the script does |
|---|---|---|
| 200 | Fine | Saves the results |
| 401 or 403 | The key is wrong, or the credit ran out | Stops and says STOPPED. Nothing saved is lost |
| 429 | Too many requests a second | Slows down and tries again |
| 5xx, or no answer | A passing fault | Waits and tries again |

## Which search finds an owner

We took 100 heating and air companies in Houston whose owner we already knew, and tried four searches on each.

| The search | The known owner's name is in the results |
|---|---|
| `who is the owner of Acme Heating in Houston, Texas` | 66 of 100 |
| `"Acme Heating" Houston owner` | 62 of 100 |
| `Acme Heating Houston owner site:linkedin.com/in` | 56 of 100 |
| `site:linkedin.com/in "Acme Heating" (owner OR founder OR president)` | 53 of 100 |
| The first one, then the third | 79 of 100 |

- The plain question won. Quotes around the name hurt: Google lists a company under one name and LinkedIn under another.
- With Claude reading the results, the first search and then the third named somebody for 69 of the 100. For 59 it was an owner we had on file. Most
  of the other 10 looked like a second owner, a husband or wife, or an older listing, so look at the quote before you trust a name.

## What goes wrong

- **The company with almost the same name.** Google always returns something. "Mikado's" the restaurant and "Mikado's" the design
  studio are both on LinkedIn. `search.py` only keeps a result that has every word that sets this company's name apart.
- **Old pages.** A BBB or directory page can name someone who sold the company years ago. The quote and the link are in the file so a person can check.
- **Reading only what Google shows.** The script reads the title and the two lines under it, and does not open LinkedIn or any other page. That is
  why it is fast and costs so little. LinkedIn's own rules forbid scraping its site, so do not write code that does.
