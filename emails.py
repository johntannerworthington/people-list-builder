#!/usr/bin/env python3
"""
Step 3. Turn each name into an address that works, check the shared addresses, and write the two files you send from.

  python3 emails.py companies.csv --estimate
  python3 emails.py companies.csv --sample 20
  python3 emails.py companies.csv
  python3 emails.py companies.csv --wiza                       # a second service for the owners the first one missed
  python3 emails.py companies.csv --exclude customers.csv      # leave out people and companies you must not email

For each owner, cheapest first:
  1. an address on the company's own website that fits the name (jane@, jroe@). Free to find, then checked
  2. Findymail, from the name and the website. It charges only when it finds one
  3. Wiza, only with --wiza, and only for the owners Findymail missed
An address a service returns goes in the file you send from only when it is at the company: on the website's domain, or on a second one
made of the company's name. People change jobs, and a service can hand you the address of somebody's other company.

Run steps 1 and 2 first.
-> out/<list>_named.csv     one row per person you can email by name
   out/<list>_shared.csv    one row per shared address (info@, office@) at the companies with no named address
   out/<list>_look_at.csv   addresses on a domain that may not be the company's, for a person to decide
   out/<list>_3_emails.csv  every company, with what was found and what was thrown away and why
"""
import argparse, collections, re, sys
from common import *
from websites import FREE_MAIL

SKIP = words_in('skip_addresses.txt')
FINDYMAIL, WIZA = 'https://app.findymail.com', 'https://wiza.co'


def fits(email, name):
    """Does the part before the @ come from this person's name? jane@, roe@, janeroe@, jroe@, jane.r@, ..."""
    first, last = name_parts(name)
    first = first or norm_text(name).split(' ')[0]
    local = re.sub(r'[^a-z]', '', email.split('@')[0].lower())
    f, l = re.sub(r'[^a-z]', '', first), re.sub(r'[^a-z]', '', last)
    if len(f) < 2:
        return False
    if not l:
        return local == f
    return local in {f, l, f + l, l + f, f[0] + l, f + l[0], l + f[0], l[0] + f} or (len(l) > 3 and local.startswith(f) and l in local)


def shared_ok(email):
    return email.split('@')[0] not in SKIP


SHARED = re.compile(r'info|office|contact|sales|hello|service|customer|mail|inquir|enquir|request|book|schedul|dispatch|team|front|desk|estimate|quote|admin')


def kind_of(email, row):
    """'shared' for info@, office@ and the company's own name. Otherwise it may be one person's own address (bryan.davis@)."""
    local = re.sub(r'[^a-z]', '', email.split('@')[0])
    words = [w for w in norm_text(short_name(row['name'])).split() if len(w) > 2]
    return 'shared' if SHARED.search(local) or any(w in local for w in words) or local in row['root'] else 'may be one person'


class Findymail:
    """Finds an address from a name and a website (1 finder credit, only when it finds one) and checks whether an address
    exists (1 verifier credit each). Both are saved."""
    def __init__(self, cache):
        self.cache, self.key = cache, os.environ.get('FINDYMAIL_API_KEY', '')
        self.limiter, self.found, self.checked, self.failed = Limiter(60, 'Findymail'), 0, 0, 0
        self.head = {'Authorization': f'Bearer {self.key}'}

    def _post(self, path, body):
        status, d = call('POST', FINDYMAIL + path, self.head, self.limiter, body, timeout=120, tries=7)
        if status in (401, 402, 403, 423):
            raise Stop(f'Findymail refused the request (HTTP {status}): a wrong key, no credits left, or a paused plan.')
        return status, d

    def find(self, name, root):
        k = f'{norm_text(name)}|{root}'
        hit = self.cache.get('findymail_find', k)
        if hit is None:
            status, d = self._post('/api/search/name', {'name': name, 'domain': root})
            if status not in (200, 201, 404, 422):
                self.failed += 1
                return ''
            hit = ((d.get('contact') or {}).get('email') or '').lower() if isinstance(d, dict) else ''
            self.found += bool(hit)
            self.cache.put('findymail_find', k, hit)
        return hit

    def works(self, email):
        """True, False, or None when there is no key or no answer."""
        if not self.key:
            return None
        hit = self.cache.get('findymail_check', email)
        if hit is None:
            status, d = self._post('/api/verify', {'email': email})
            if status == 422:
                hit = False
            elif status not in (200, 201) or not isinstance(d, dict):
                self.failed += 1
                return None
            else:
                hit = bool(d.get('verified'))
            self.checked += 1
            self.cache.put('findymail_check', email, hit)
        return hit


class Wiza:
    """A second service for the owners the first one missed. 2 credits for each address it returns, also when the address
    turns out to be at another company."""
    def __init__(self, cache):
        self.cache, self.key = cache, os.environ.get('WIZA_API_KEY', '')
        self.limiter, self.charged, self.failed = Limiter(5, 'Wiza'), 0, 0
        self.head = {'Authorization': f'Bearer {self.key}'}

    def find(self, name, root):
        k = f'{norm_text(name)}|{root}'
        hit = self.cache.get('wiza_find', k)
        if hit is not None:
            return hit
        status, d = call('POST', WIZA + '/api/individual_reveals', self.head, self.limiter, {
            'individual_reveal': {'full_name': name, 'domain': root}, 'enrichment_level': 'partial',
            'email_options': {'accept_work': True, 'accept_personal': False}})
        if status in (401, 402, 403):
            raise Stop(f'Wiza refused the request (HTTP {status}): a wrong key or no credits left.')
        rid = ((d.get('data') or {}).get('id')) if isinstance(d, dict) else None
        for _ in range(60 if rid else 0):
            time.sleep(3)
            status, d = call('GET', f'{WIZA}/api/individual_reveals/{rid}', self.head, self.limiter)
            data = (d.get('data') or {}) if isinstance(d, dict) else {}
            if data.get('status') in ('finished', 'failed'):
                hit = [(e.get('email') or '').lower() for e in data.get('emails') or [] if e.get('email')]
                hit = list(dict.fromkeys(hit + ([data['email'].lower()] if data.get('email') else [])))
                self.charged += 2 * bool(hit)
                self.cache.put('wiza_find', k, hit)
                return hit
        self.failed += 1
        return []


def read_excludes(paths):
    """Who to leave out. A website takes the whole company out. So does an address at a company: when somebody there says no, do not
    write to the person at the next desk. A Gmail or other free address takes out that address, and the company that shows it."""
    people, companies = set(), set()
    for p in paths:
        text = pathlib.Path(p).read_text(encoding='utf-8-sig', errors='replace').lower()
        for e in EMAIL.findall(text):
            people.add(e)
            if e.split('@')[1] not in FREE_MAIL:
                companies.add(root_domain(e.split('@')[1]))
        for cell in re.split(r'[,;\t\r\n"]+', text):
            cell = cell.strip()
            if '@' not in cell and ' ' not in cell and re.fullmatch(r'(https?://)?[a-z0-9.-]+\.[a-z]{2,24}(/\S*)?', cell) and own_host(cell):
                companies.add(root_domain(cell))
    return people, companies


def main():
    ap = argparse.ArgumentParser(description='Step 3: names to working addresses, and the two files you send from')
    add_list_options(ap)
    ap.add_argument('--estimate', action='store_true', help='say what it will do and cost, then stop')
    ap.add_argument('--wiza', action='store_true', help='ask Wiza for the owners Findymail missed')
    ap.add_argument('--wiza-limit', type=int, default=0, help='at most this many owners to Wiza')
    ap.add_argument('--exclude', action='append', default=[], metavar='FILE', help='customers, people who said no, lists you already emailed')
    args = ap.parse_args()
    load_env()
    before = next((p for p in (out_file(args, '2_search'), out_file(args, '1_websites')) if p.exists()), None)
    if not before:
        sys.exit('Run step 1 first (python3 websites.py ...).')
    first = out_file(args, '1_websites')
    if before != first and first.exists() and first.stat().st_mtime > before.stat().st_mtime:
        sys.exit('Step 1 was run again after step 2, so the Google names are older than the website names. Run step 2 again first (search.py).')
    if args.wiza and not os.environ.get('WIZA_API_KEY'):
        sys.exit('WIZA_API_KEY is empty. Put it in .env, or run without --wiza.')
    rows, header = read_list(before, overrides=args.col)
    common = common_words(rows)
    no_people, no_companies = read_excludes(args.exclude)
    for r in rows:
        x = r['raw']
        r['site'] = x['site_emails'].split()
        r['mine'] = [e for e in r['site'] if x['owner_name'] and fits(e, x['owner_name'])]
        r['full'] = bool(name_parts(x['owner_name'])[1] and r['root'])
        r['out'] = r['root'] in no_companies or any(e in no_people for e in r['site'])
    owners = [r for r in rows if r['full'] and not r['out']]
    to_check = list(dict.fromkeys(e for r in rows if not r['out'] for e in r['site'] if shared_ok(e)))
    ask = list({(norm_text(r['raw']['owner_name']), r['root']): r for r in owners if not r['mine']}.values())
    print(f'\nReading {before.relative_to(HERE)}: {len(rows):,} companies, {len(owners):,} with an owner\'s full name.')
    if args.estimate:
        if not os.environ.get('FINDYMAIL_API_KEY'):
            print('  There is no FINDYMAIL_API_KEY yet. Without one nothing below is looked up or checked.')
        print(f'  {len(to_check):,} addresses from the websites to check: {len(to_check):,} Findymail verifier credits.')
        print(f'  {len(ask):,} owners to look up: up to {len(ask):,} Findymail finder credits (only the ones it finds).')
        print('  With --wiza, 2 credits for each address it returns for the owners Findymail missed.')
        return

    cache = Cache()
    fm, wiza = Findymail(cache), None
    if not fm.key:
        print('  There is no FINDYMAIL_API_KEY in .env, so no owner is looked up and nothing is checked. You get the addresses\n'
              '  the websites show, marked "not checked". Check them with any verifier before you send to them.')
    print('\nChecking the addresses from the websites')
    works = dict(zip(to_check, pool(fm.works, to_check, 100, 'addresses checked')))
    print('\nLooking up the owners')
    # an owner whose own address was on the site but does not work is looked up too
    ask = list({(norm_text(r['raw']['owner_name']), r['root']): r for r in owners if fm.key and not any(works.get(e) for e in r['mine'])}.values())
    key = lambda r: (norm_text(r['raw']['owner_name']), r['root'])
    got = dict(zip([key(r) for r in ask], pool(lambda r: fm.find(r['raw']['owner_name'], r['root']), ask, 100, 'owners asked at Findymail')))
    look = []                                                      # addresses on a domain that may not be this company's: a person decides
    for r in ask:
        if got[key(r)] and not company_domain(got[key(r)], r, common):
            look.append((r, got[key(r)], 'Findymail'))
            got[key(r)] = ''
    second = {}
    if args.wiza:
        wiza = Wiza(cache)
        missed = [r for r in ask if not got.get(key(r))]
        missed = missed[:args.wiza_limit] if args.wiza_limit else missed
        for r, es in zip(missed, pool(lambda r: wiza.find(r['raw']['owner_name'], r['root']), missed, 20, 'owners asked at Wiza')):
            good = [e for e in es if company_domain(e, r, common)]
            if es and not good:
                look.append((r, es[0], 'Wiza'))
            good = [e for e in good if fm.works(e) or not fm.key]                                # checked again, by somebody else
            if good:
                second[key(r)] = good[0]

    def say(e, r):
        """What the file says about an address: 'works', 'not checked' (no Findymail key), and a note when it is on a second domain."""
        note = '' if company_domain(e, r, common) != 'second' else ', on a second domain'
        return ('works' if fm.key else 'not checked') + note
    n, named, shared, seen, thrown = collections.Counter(), [], [], set(), collections.Counter()
    for r in rows:
        x, k = r['raw'], key(r)
        usable = lambda e: shared_ok(e) and (works.get(e) or not fm.key)                         # with a key, only the ones that passed the check
        mine = next((e for e in r['mine'] if usable(e)), '')
        if r['out']:
            x.update(owner_email='', owner_email_from='', owner_email_check='on your exclude list')
        elif mine:
            x.update(owner_email=mine, owner_email_from='website', owner_email_check=say(mine, r))
        elif r['full'] and got.get(k):
            x.update(owner_email=got[k], owner_email_from='Findymail', owner_email_check=say(got[k], r))
        elif r['full'] and second.get(k):
            x.update(owner_email=second[k], owner_email_from='Wiza', owner_email_check=say(second[k], r))
        else:
            x.update(owner_email='', owner_email_from='', owner_email_check='')
        keep, out_why = [], []
        for e in r['site']:
            if e == x['owner_email']:
                continue
            why = ('on your exclude list' if r['out'] else 'not for cold email' if not shared_ok(e) else '' if usable(e)
                   else 'does not work' if works.get(e) is False else 'the check got no answer')
            if why:
                out_why.append(f'{e} ({why})')
                thrown[why] += e not in seen
                seen.add(e)
            else:
                keep.append(e)
        keep.sort(key=lambda e: kind_of(e, r) != 'shared')
        x['shared_emails'], x['thrown_away'] = ' '.join(keep), '; '.join(out_why)
        n['owner'] += bool(x['owner_email'])
        n['shared only'] += bool(keep and not x['owner_email'])
        n['nothing'] += not keep and not x['owner_email']
        n['from ' + x['owner_email_from']] += bool(x['owner_email'])
        if r['out']:
            n['excluded'] += 1
            continue
        first, last = name_parts(x['owner_name'])
        base = {'company': r['name'], 'website': r['root'], 'city': r['city'], 'state': r['state'], **x}
        if x['owner_email']:
            named.append({**base, 'email': x['owner_email'], 'first_name': (first or norm_text(x['owner_name'])).title(), 'last_name': last.title(),
                          'title': x['owner_title'], 'email_check': x['owner_email_check']})
        else:
            shared += [{**base, 'email': e, 'kind': kind_of(e, r), 'email_check': say(e, r)} for e in keep[:1]]

    def once(people):
        """One row for each address: two locations of one company often share an owner, and nobody should get the email twice."""
        out, used = [], set()
        for p in people:
            if p['email'] not in used and p['email'] not in no_people:
                used.add(p['email'])
                out.append(p)
        return out, len(people) - len(out)
    named, twice = once(named)
    have = {p['email'] for p in named}
    shared, twice2 = once([p for p in shared if p['email'] not in have])

    extra = ['owner_email', 'owner_email_from', 'owner_email_check', 'shared_emails', 'thrown_away']
    every = out_file(args, '3_emails')
    write_csv(every, [r['raw'] for r in rows], [h for h in header if h not in extra] + extra)
    f1, f2 = out_file(args, 'named'), out_file(args, 'shared')
    front = ['email', 'first_name', 'last_name', 'title', 'company', 'website', 'city', 'state', 'email_check', 'owner_source', 'owner_quote', 'owner_page']
    write_csv(f1, named, front)
    write_csv(f2, shared, ['email', 'kind', 'company', 'website', 'city', 'state', 'email_check', 'owner_name', 'owner_title'])

    t = len(rows)
    line = lambda c, s: print(f'  {c:>6,}  {c * 100 / max(1, t):>3.0f} in 100  {s}')
    print(f'\nOut of {t:,} companies:')
    line(sum(1 for r in rows if r['raw']['owner_name']), 'have a person\'s name')
    line(n['owner'], f'have that person\'s own address (website {n["from website"]:,}, Findymail {n["from Findymail"]:,}' + (f', Wiza {n["from Wiza"]:,}' if args.wiza else '') + ')')
    line(n['shared only'], 'have a shared address only')
    line(n['nothing'], 'have no address at all')
    gone = [f'{c:,} {w}' for w, c in thrown.items() if c]
    print('Thrown away: ' + ('; '.join(gone) or 'nothing'))
    if twice + twice2 or n['excluded']:
        print(f'Same address at more than one company or location, written once: {twice + twice2:,}. Companies on your exclude list: {n["excluded"]:,}.')
    print(f'Credits: {fm.found:,} Findymail finder, {fm.checked:,} Findymail verifier' + (f', {wiza.charged:,} Wiza' if wiza else ''))
    if fm.failed + (wiza.failed if wiza else 0):
        print(f'{fm.failed + (wiza.failed if wiza else 0):,} got no answer. Run the same command again: only those are asked.')
    f3 = out_file(args, 'look_at')
    f3.unlink(missing_ok=True)
    if look:
        write_csv(f3, [{'company': r['name'], 'website': r['root'], 'owner_name': r['raw']['owner_name'], 'address': a, 'from': s} for r, a, s in look],
                  ['company', 'website', 'owner_name', 'address', 'from'])
        print(f'\n{len(look):,} addresses are on a domain that may not be this company\'s. They are in {f3.relative_to(HERE)}, not in the files you send from.\n'
              'Open each domain. Same company: copy the row into your named file. Somebody else: leave it.')
    print(f'\n-> {f1.relative_to(HERE)}   {len(named):,} people\n-> {f2.relative_to(HERE)}  {len(shared):,} shared addresses\n-> {every.relative_to(HERE)}')


if __name__ == '__main__':
    try:
        main()
    except Stop as e:
        sys.exit(f'\nSTOPPED: {e}\nNothing already paid for is lost. Fix it and run the same command again.')
    except KeyboardInterrupt:
        sys.exit('\nStopped. Everything so far is saved. Run the same command again to carry on.')
