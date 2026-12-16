# Find the owner of every company on your list, and an address that works

You have a list of companies. To email them you need a person, and an address for that person. This folder finds both, on your own
computer, with services you pay by the search. You open it in Claude Code, tell it which file, and it walks you through.

You need a CSV with a company name and a website in each row. The folders from the Building Company Lists lessons make one.

## What you get

| File | What is in it |
|---|---|
| `out/<list>_named.csv` | One row per person: address, first name, last name, title, company, and the words and link that prove who they are |
| `out/<list>_shared.csv` | One shared address (info@, office@) for each company with no named address. These get a different email |
| `out/<list>_look_at.csv` | Addresses on a domain that may not be the company's. You open each one and decide |
| `out/<list>_3_emails.csv` | Every company on your list, with what was found, and what was thrown away and why |

## The idea

It is two jobs. **Find the person. Then find the person's address.** You could do it by hand for one company in a few minutes: open the website, look at
the about page and the team page, and if nobody is named, ask Google who owns it. This does the same for every row, cheapest way first.

1. **The company's website** (`websites.py`). Your computer opens the home page and up to four more: about, team, contact. That is free. Addresses are
   found by their shape, with no AI. Names need a reader, so a small Claude model reads the parts of the page near words like owner, founder and
   started. With every name it has to copy the words that show it, and the script checks those words are on the page. No quote, no name.
2. **Google** (`search.py`). For the companies whose website names nobody, it asks Google "who is the owner of ...". If that gives nothing, it looks
   for their LinkedIn profile in Google. Claude reads the results, and only keeps one that is about this company, in this state.
3. **The address** (`emails.py`). First an address on the website that fits the name. Then [Findymail](https://findymail.com), which works it out from
   the name and the website and checks it. The addresses from the websites are checked too. An address on a domain that may belong to another company is put
   aside for you to look at.

## How to use it (with Claude Code)

1. Open this folder in Claude Code.
2. Put your list in the folder, or know where it is.
3. Say: **"Find the owners for my list. The file is companies.csv."**

It reads your file, asks who can say yes to your offer, does one company by hand with you, and tries 20 companies before anything else. It tells you the cost and
waits for your yes. No list yet? Say "show me with the sample list". Those twelve companies are real, so look but do not email them.

**Keys.** Claude Code asks for these and saves them in a file that stays on your computer.

| Key | For | Price we saw in December 2026 |
|---|---|---|
| [Serper](https://serper.dev) | Step 2 | $1 per 1,000 searches on the smallest pack. 2,500 free to start |
| [Findymail](https://findymail.com) | Step 3 | $99 a month for 5,000 found addresses and 5,000 checks |
| [Parallel](https://parallel.ai), optional | Websites your computer cannot open | $1 per 1,000 pages |
| [Wiza](https://wiza.co), optional | Owners Findymail missed | 2 credits per address, $0.025 a credit, $50 minimum |

Claude Code itself does the reading, so there is no AI key to buy. It counts toward your Claude plan.

## Or run it yourself

```
python3 websites.py companies.csv --estimate    # every step has --estimate (no cost) and --sample 20
python3 websites.py companies.csv
python3 search.py companies.csv --place "Houston, Texas"     # --place is for rows with no city
python3 emails.py companies.csv --exclude customers.csv
```

Nothing to install. Everything that was read or paid for is saved in `out/cache.sqlite`, so running a step again costs nothing.

## What happened when we ran it

1,161 heating and air companies in Houston, the list from the lesson *Checking Every Company*. December 2026.

| | Companies | |
|---|---|---|
| On the list | 1,161 | |
| The website names who runs it | 246 | 21 in 100 |
| After asking Google too | 572 | 49 in 100 |
| We have that person's own working address | 293 | 25 in 100 |
| Only a shared address works | 405 | 35 in 100 |
| No address that works | 463 | 40 in 100 |

- **Cost:** about 1,600 Serper searches ($1.60), $0.49 on Parallel, about $1.60 of Claude reading at list price, and at Findymail 246 of the 5,000 finder credits and
  790 of the 5,000 checker credits in the $99 plan. About 25 minutes of running.
- **The Better Business Bureau was the surprise.** Of the 349 names we took from Google, 136 were on a LinkedIn profile and 105 on a BBB page, which
  often has a line like "Business Management: Mr. John Smith, Owner". (That is more than 572 minus 246, because Google also gave the full name of some
  owners whose website only used a first name.)
- **One printed address in five was dead.** We checked 790 addresses that were printed on the companies' own websites, and 169 did not work.
- **The finder found half.** Of 500 owners we asked Findymail about, it found an address for 246. More than half of the addresses were only the first name (jane@).
- **Some companies use two domains.** The website is on one and the mail is on another. The script keeps an address when its domain is made of the company's name.
- We read 50 of the names that came from Google against the result they came from. All 50 were about the right company. Two rested on thin
  evidence, like one angry review. So read the quote before you greet somebody by name.

## Why it sends the model so little

Reading less cost less and found just as many owners. AI models charge by the token, which is about three quarters of a word.

We took 204 websites of trades companies and gave the same model the same pages in five shapes. On 104 of them, we knew the owner was named.

| What the model got | Tokens for one company | Owners found, of 104 | 10,000 companies at $0.10 per million tokens |
|---|---|---|---|
| The page's code (HTML) | 200,457 | not run on all, see below | $200 |
| The page as markdown | 7,467 | 91 | $7.47 |
| Only the text | 2,429 | 92 | $2.43 |
| Text near the wide list of words, 200 characters each side (what this folder does) | 694 | 91 | $0.69 |
| Text near a title only, 100 characters each side | 101 | 76 | $0.10 |

On 30 of those sites we also sent the full code: it found 26, the plain text found 27, and the parts near the words found 27. So reading less did not find fewer owners, as
long as the list of words was wide enough. "Owner" and "founder" alone miss "Jane started the company in 1998". The words are in `websites.py` (`cue_words`).

## When something looks wrong

- **A name from a review.** The reviewer is never the owner, and the model is told so. But "Dave, the owner, came himself" does give you the owner's first name.
- **A person who does not exist.** Some websites still have the invented team that came with their template. The quote is really on the page, so the script cannot tell. You can.
- **A company with the same name.** Look at the link in `owner_page`. Is it the same city?
- **The wrong kind of person.** Change `titles.txt`, then run steps 1, 2 and 3 again. The pages and the searches are saved, so only the reading is done again.

## Good manners, and the law

This folder finds addresses. It sends nothing. In the United States, the CAN-SPAM rules apply to every business email, to info@ addresses as well: say who you are, give a postal
address, and stop when someone asks you to. If a website says its addresses may not be collected, leave that company out. Canada, the United Kingdom and the European Union are stricter, so this is written for companies in the United States.
Anyone who says no goes in a file you pass with `--exclude`, for good. An address at a company takes the whole company out. It does not open LinkedIn. It only reads what Google shows. You are responsible for how you use it.
