"""
common.py: the parts every step shares. Reading your list, saving what was paid for, reading web pages, and asking
Claude to read text. Standard library only.
"""
import collections, concurrent.futures as cf, csv, hashlib, html, html.parser, http.client, json, multiprocessing, os
import pathlib, random, re, shutil, sqlite3, ssl, subprocess, sys, tempfile, threading, time
import unicodedata, urllib.error, urllib.parse, urllib.request, zlib

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / 'out'
csv.field_size_limit(10 ** 9)


class Stop(Exception):
    """A key was refused or an account is out of credit: stop the run instead of writing wrong answers."""


def load_env():
    f = HERE / '.env'
    if f.exists():
        for line in f.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# ------------------------------------------------------------------------------------------------ your list
COLUMNS = {
    'name': ['company', 'company name', 'business name', 'business', 'name', 'account', 'account name', 'organization', 'organization name', 'title'],
    'website': ['website', 'site', 'url', 'link', 'web', 'domain', 'root domain', 'company website', 'company url',
                'company domain', 'website url', 'web site', 'homepage'],
    'address': ['address', 'full address', 'street address', 'location'],
    'city': ['city'], 'state': ['state'],
}


def norm_header(h):
    return re.sub(r'[^a-z0-9]+', ' ', re.sub(r'([a-z])([A-Z])', r'\1 \2', h or '').lower()).strip()


def words_in(path):
    """The words in a plain text list (not_own_site.txt, skip_addresses.txt). Lines that start with # are notes."""
    return {w.lower() for line in (HERE / path).read_text().splitlines() if not line.startswith('#') for w in line.split()}


NOT_OWN_SITE = words_in('not_own_site.txt')
TWO_PART = {'co.uk', 'org.uk', 'com.au', 'net.au', 'co.nz', 'com.mx', 'com.br', 'co.za', 'co.in'}


def host_of(u):
    u = (u or '').strip().lower().split('://', 1)[-1].split('/', 1)[0].split('?', 1)[0]
    return u[4:] if u.startswith('www.') else u


def root_domain(host):
    p = host_of(host).split('.')
    n = 3 if len(p) >= 3 and '.'.join(p[-2:]) in TWO_PART else 2
    return '.'.join(p[-n:]) if len(p) >= 2 else ''


def own_host(url):
    """The company's own website, or '' when the listing only has a Facebook page, a directory or a page builder."""
    h = host_of(url)
    return h if '.' in h and root_domain(h) not in NOT_OWN_SITE else ''


STATES = dict(p.split(':') for p in ('AL:Alabama AK:Alaska AZ:Arizona AR:Arkansas CA:California CO:Colorado CT:Connecticut DE:Delaware FL:Florida '
    'GA:Georgia HI:Hawaii ID:Idaho IL:Illinois IN:Indiana IA:Iowa KS:Kansas KY:Kentucky LA:Louisiana ME:Maine MD:Maryland MA:Massachusetts '
    'MI:Michigan MN:Minnesota MS:Mississippi MO:Missouri MT:Montana NE:Nebraska NV:Nevada NH:New_Hampshire NJ:New_Jersey NM:New_Mexico '
    'NY:New_York NC:North_Carolina ND:North_Dakota OH:Ohio OK:Oklahoma OR:Oregon PA:Pennsylvania RI:Rhode_Island SC:South_Carolina '
    'SD:South_Dakota TN:Tennessee TX:Texas UT:Utah VT:Vermont VA:Virginia WA:Washington WV:West_Virginia WI:Wisconsin WY:Wyoming '
    'DC:District_of_Columbia').split())
STATE_OF = {v.replace('_', ' ').lower(): k for k, v in STATES.items()}


def state_code(state):
    """'Texas' or 'tx' -> 'TX'"""
    return STATE_OF.get(state.strip().lower(), state.strip().upper())


def city_state(row):
    """('Houston', 'TX') from city and state columns, or from the end of an address like '..., Houston, TX 77057'."""
    if row['city'] or row['state']:
        return row['city'], state_code(row['state'])
    names = '|'.join(v.replace('_', ' ') for v in STATES.values())
    m = re.search(r"([A-Za-z .'-]+),\s*([A-Z]{2}|" + names + r")(?:\s+\d{5}(?:-\d{4})?)?(?:,\s*(?:USA|United States))?\s*$", row['address'] or '')
    return (m.group(1).strip(), state_code(m.group(2))) if m else ('', '')


def read_list(path, limit=0, sample=0, overrides=()):
    """-> (rows, header). Each row keeps everything it came with in row['raw']."""
    path = pathlib.Path(path)
    if not path.exists():
        sys.exit(f'There is no file at {path}')
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        header, raw = list(reader.fieldnames or []), list(reader)
    cols = {}
    for field, names in COLUMNS.items():
        for n in names:
            h = next((h for h in header if norm_header(h) == n), None)
            if h:
                cols[field] = h
                break
    cols.update(dict(o.split('=', 1) for o in overrides))
    if 'website' not in cols or 'name' not in cols:
        sys.exit(f'Could not tell which columns hold the company name and the website. Columns: {header}\n'
                 f'Say it by hand, in every step: --col name="Account" --col website="Company URL"')
    print(f'Columns used: ' + ', '.join(f'{f} = "{h}"' for f, h in cols.items()))
    rows = []
    for i, x in enumerate(raw):
        r = {f: (x.get(cols.get(f, '')) or '').strip() for f in COLUMNS}
        r.update(i=i, raw=x, host=own_host(r['website']), root=root_domain(own_host(r['website'])))
        r['city'], r['state'] = city_state(r)
        rows.append(r)
    if sample and sample < len(rows):
        rows = [rows[i] for i in sorted(random.Random(7).sample(range(len(rows)), sample))]
    elif limit:
        rows = rows[:limit]
    return rows, header


def add_list_options(ap):
    ap.add_argument('csv', help='your list of companies: any CSV with a company name and a website column')
    ap.add_argument('--limit', type=int, default=0, help='only the first N companies')
    ap.add_argument('--sample', type=int, default=0, help='N companies picked at random (always the same ones)')
    ap.add_argument('--col', action='append', default=[], metavar='FIELD=COLUMN', help='name a column by hand')


def out_file(args, what):
    """out/<list>_<what>.csv, or out/<list>_sample_<what>.csv for a try, so a try never replaces a finished file."""
    OUT.mkdir(exist_ok=True)
    return OUT / f'{pathlib.Path(args.csv).stem}{"_sample" if args.sample else "_first" if args.limit else ""}_{what}.csv'


def write_csv(path, rows, columns):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, columns, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------------------------------------ saved answers
class Cache:
    """Everything that cost time or money, in one file (out/cache.sqlite), so running again never pays twice."""
    def __init__(self):
        OUT.mkdir(exist_ok=True)
        self.db = sqlite3.connect(OUT / 'cache.sqlite', check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS kv (kind TEXT, k TEXT, json TEXT, PRIMARY KEY (kind, k))')
        self.lock = threading.Lock()

    def get(self, kind, k):
        with self.lock:
            row = self.db.execute('SELECT json FROM kv WHERE kind=? AND k=?', (kind, k)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, k, value):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO kv VALUES (?,?,?)', (kind, k, json.dumps(value)))
            self.db.commit()


def hash_text(*parts):
    return hashlib.sha1('\x1f'.join(parts).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ calling a service
class Limiter:
    """Spaces requests out so you stay under a service's limit. Slows itself down when the service says 429."""
    def __init__(self, per_second, name):
        self.gap, self.next, self.lock, self.name, self.slowed = 1.0 / per_second, 0.0, threading.Lock(), name, 0

    def wait(self):
        with self.lock:
            t = max(time.monotonic(), self.next)
            self.next = t + self.gap
        time.sleep(max(0, t - time.monotonic()))

    def slow_down(self):
        with self.lock:
            if time.monotonic() - self.slowed > 5:
                self.slowed, self.gap = time.monotonic(), self.gap * 1.5


_local = threading.local()


def call(method, url, headers, limiter, body=None, timeout=90, tries=5):
    """-> (status, parsed json or text). Keeps the connection open and tries again when throttled or cut off."""
    u, status, text = urllib.parse.urlsplit(url), 0, ''
    data = json.dumps(body).encode() if body is not None else None
    conns = _local.__dict__.setdefault('conns', {})
    for attempt in range(tries):
        limiter.wait()
        try:
            conn = conns.get(u.netloc) or http.client.HTTPSConnection(u.netloc, timeout=timeout)
            conns[u.netloc] = conn
            conn.request(method, (u.path or '/') + (f'?{u.query}' if u.query else ''), body=data, headers={
                'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'people-list-builder/1.0', **headers})
            r = conn.getresponse()
            status, raw = r.status, r.read()
            if status in (200, 201):
                return status, json.loads(raw)
            text = raw.decode('utf8', 'replace')[:400]
            if status == 429:
                limiter.slow_down()
            elif status not in (500, 502, 503, 504):
                return status, text
        except Exception as e:
            conns.pop(u.netloc, None)
            status, text = 0, f'{type(e).__name__}: {e}'
        time.sleep(min(30, 2 ** attempt + random.random()))
    return status, text


def pool(fn, items, workers, label):
    """Run fn over items, several at a time, with a progress line. A Stop from any of them ends the run."""
    out, t0 = [], time.time()
    ex = cf.ThreadPoolExecutor(workers)
    try:
        for i, res in enumerate(ex.map(fn, items), 1):
            out.append(res)
            if i % 25 == 0 or i == len(items):
                print(f'    {label}: {i}/{len(items)}  ({time.time() - t0:.0f}s)', end='\r', flush=True)
    except BaseException:
        ex.shutdown(wait=True, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    if items:
        print()
    return out


# ------------------------------------------------------------------------------------------------ email addresses
EMAIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+'\-]*@[A-Za-z0-9][A-Za-z0-9.\-]*\.[A-Za-z]{2,24}")
# things that look like an address and are not: image names (logo@2x.png), error trackers, template placeholders
NOT_AN_EMAIL = re.compile(r'^x+@|\.(png|jpe?g|gif|webp|svg|avif|ico|css|js|json|woff2?)$|@\dx|sentry|wixpress|@example\.|@domain\.|'
                          r'@(your|my)?(company|domain|site|website|email|business)\.|@email\.|@mysite|@address\.|^(you|your|name|user|username|email|firstname|'
                          r'yourname|youremail|johndoe|john\.doe|jane\.doe|example|test)@|latofonts|impallari|indiantype|typemade|\.local$|@sample|@test\.', re.I)


def hidden_emails(page):
    """Cloudflare hides addresses on a page by scrambling them: the first two characters are a key, and every pair after
    that is one letter mixed with it. A browser unscrambles them for you. A script has to do it itself."""
    out = []
    for a, b in re.findall(r'data-cfemail="([0-9a-fA-F]+)"|/cdn-cgi/l/email-protection#([0-9a-fA-F]+)', page):
        code = a or b
        try:
            raw = bytes.fromhex(code)
            out.append(bytes(c ^ raw[0] for c in raw[1:]).decode('utf8'))
        except ValueError:
            pass
    return out


def find_emails(page, text):
    """Every address on a page, without AI: the text people read, the mailto links, the hidden ones, and the notes sites
    leave for search engines. -> addresses in lower case, in the order found"""
    found = EMAIL.findall(text)
    found += [urllib.parse.unquote(html.unescape(m)).split('?')[0] for m in re.findall(r'mailto:([^"\'<>\s]+)', page, re.I)]
    found += hidden_emails(page)
    found += re.findall(r'"email"\s*:\s*"(?:mailto:)?([^"\s]+@[^"\s]+)"', page, re.I)
    out = []
    for e in found:
        e = re.sub(r'^[\d.-]{7,}(?=[a-z])', '', e.strip().strip('.').lower())                     # a phone number stuck to the front
        if EMAIL.fullmatch(e) and len(e) < 70 and not NOT_AN_EMAIL.search(e) and e not in out:
            out.append(e)
    # words printed right up against an address stick to it (jc@acme.comcall). Keep the clean one
    stuck = lambda e, o: o in e and (o.split('@')[1] != e.split('@')[1] or re.fullmatch(r'(e-?mail|mail|contact|us|at|to|or)+', e[:-len(o)]))
    return [e for e in out if not any(stuck(e, o) for o in out if o != e)]


def short_name(name):
    """The name people use: 'Acme Air & Heat LLC - Houston, TX' -> 'Acme Air & Heat'."""
    n = re.split(r'\s[|–—-]\s|\s*[|:]\s*', re.sub(r'[®™©]', '', name or ''))[0]
    front = n.split(',')[0]
    if len(front.split()) > 1:                                   # 'Acme Plumbing, Air & Electric', but not 'Smith, Jones & Sons'
        n = front
    n = re.sub(r"(?:[\s,]+(?:llc|inc|corp|co|ltd|pllc|llp|l\.l\.c|incorporated|corporation)\b\.?)+\s*$", '', n, flags=re.I)
    return re.sub(r'\s+', ' ', n).strip(' ,.-&')


def common_words(rows):
    """Words that are in many of the names on this list (air, heating, houston). They cannot tell two companies apart."""
    seen = collections.Counter(w for r in rows for w in set(norm_text(short_name(r['name'])).split()))
    return {w for w, c in seen.items() if c >= max(4, len(rows) * 0.02)} | {'the', 'and', 'of', 'in', 'a', 's', 'services', 'service', 'company', 'group'}


# Words that say what a company does, one line for each trade. A company's second domain often swaps one for another (hvac for
# "ac and heat"), but never for a word from a different trade: summitplumbing.com is not summitfinancial.com
TRADES = [set(line.split()) for line in """hvac ac air heat heating cool cooling conditioning refrigeration mechanical duct ducts comfort
plumbing plumber plumbers drain drains sewer
electric electrical electrician electricians
roof roofing roofs
construction contracting contractor contractors builders building remodeling
clean cleaning cleaners janitorial
dental dentist dentistry smiles orthodontics
medical health clinic care doctors
law legal lawyer lawyers attorney attorneys
financial finance wealth advisors advisory capital
restaurant cafe grill kitchen bar food foods
landscaping lawn garden landscape""".splitlines()]
GLUE = set('a and the of in s co company companies inc llc group service services repair repairs pro pros team usa us online mail'.split())
PLAIN = set().union(GLUE, *TRADES, 'home homes house solutions systems expert experts office offices design studio shop store best quality american national city'.split())


def made_of(label, words):
    """Can this domain name be built only from these words? 'aspenacandheat' from aspen, ac, and, heat: yes."""
    good = {0}
    for end in range(1, len(label) + 1):
        if any(end - len(w) in good and label.startswith(w, end - len(w)) for w in words if len(w) <= end):
            good.add(end)
    return len(label) in good


def company_domain(email, row, common):
    """Is this address at the company? 'own' on the website's own domain, 'second' on another domain made only of the company's
    name, its trade and its place (the site is aspenhvachouston.com and the mail is @aspenacandheat.com), '' for anything else."""
    d = root_domain(email.split('@')[1])
    if not row['root'] or d == row['root']:
        return 'own' if row['root'] else ''
    name = norm_text(short_name(row['name'])).split()
    tell = [w for w in name if len(w) >= 4 and w not in common and w not in PLAIN]        # the words that set this company apart
    label = re.sub(r'[^a-z0-9]', '', d.split('.')[0])
    if len(name) > 1 and label == ''.join(name):                  # the whole name: cleanairmechanical.com for Clean Air Mechanical
        return 'second'
    place = norm_text(row['city']).split() + norm_text(STATES.get(row['state'], '').replace('_', ' ')).split() + [row['state'].lower()]
    trade = set().union(*(t for t in TRADES if t & set(name)))
    if tell and tell[0] in label and made_of(label, set(name) | GLUE | trade | common | {p for p in place if p}):
        return 'second'
    return ''


# ------------------------------------------------------------------------------------------------ reading web pages
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
MIN_TEXT = 250            # a page with less text than this was not really read
MAX_TEXT = 20000          # how much text of one page is kept
SKIP_TAGS = {'script', 'style', 'noscript', 'svg', 'template', 'iframe'}
BLOCK_TAGS = {'p', 'div', 'br', 'li', 'ul', 'ol', 'tr', 'td', 'th', 'table', 'section', 'article', 'header', 'footer', 'nav', 'h1',
              'h2', 'h3', 'h4', 'h5', 'h6', 'form', 'option', 'button', 'a', 'main', 'aside', 'dd', 'dt', 'figcaption', 'blockquote'}
WALL = re.compile(r"just a moment|checking your browser|attention required|verify you are (a )?human|enable javascript|"
                  r"javascript is (required|disabled)|requires javascript|access denied|are you a robot|captcha|request blocked|"
                  r"unusual traffic|ddos protection|please wait while|pardon our interruption|403 forbidden", re.I)


class _Text(html.parser.HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.skip, self.in_title, self.title, self.parts, self.links = base, 0, False, [], [], []

    def handle_starttag(self, tag, attrs):
        if tag == 'title':
            self.in_title = True
            return
        a = dict(attrs)
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        href = (a.get('href') or '').strip() if tag == 'a' else ''
        if href and not href.lower().startswith(('#', 'javascript:', 'mailto:', 'tel:', 'sms:', 'data:')):
            try:
                self.links.append(urllib.parse.urljoin(self.base, href))
            except ValueError:
                pass
        if tag == 'img' and a.get('alt') and not self.skip:
            self.parts.append(' ' + a['alt'] + ' ')
        if tag in BLOCK_TAGS:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        elif tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK_TAGS:
            self.parts.append('\n')

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skip:
            self.parts.append(data)


def parse_page(page, base):
    p = _Text(base)
    try:
        p.feed(page[:2_000_000])
        p.close()
    except Exception:
        pass
    text = re.sub(r'[ \t\r\f\v]+', ' ', ''.join(p.parts).replace('\xa0', ' '))
    text = re.sub(r' ?\n[ \n]*', '\n', text).strip()
    return {'title': re.sub(r'\s+', ' ', ''.join(p.title)).strip(), 'text': text[:MAX_TEXT], 'links': list(dict.fromkeys(p.links))[:400],
            'emails': find_emails(page, text), 'chars_of_code': len(page), 'host': host_of(base), 'src': 'this computer'}


def read_page_here(key, timeout=10):
    """key is 'acme.com' or 'acme.com/about'. -> (page, None) when this computer could read it, else (None, why)."""
    host, _, path = key.partition('/')
    loose = ssl.create_default_context()
    loose.check_hostname, loose.verify_mode = False, ssl.CERT_NONE       # small sites often have a broken certificate
    openers = [urllib.request.build_opener(urllib.request.HTTPSHandler(context=c)) for c in (ssl.create_default_context(), loose)]
    urls = [f'https://{host}/{path}', f'https://www.{host}/{path}', f'http://{host}/{path}']
    if host.count('.') > 1:
        urls.pop(1)
    why = 'could not connect'
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html,*/*;q=0.8', 'Accept-Language': 'en-US,en;q=0.9',
                                                       'Accept-Encoding': 'gzip, deflate'})
            try:
                resp = openers[0].open(req, timeout=timeout)
            except urllib.error.URLError as e:
                if 'CERTIFICATE_VERIFY_FAILED' not in str(e):
                    raise
                resp = openers[1].open(req, timeout=timeout)
            with resp as r:
                if 'html' not in (r.headers.get('Content-Type') or 'html').lower():
                    why = 'not a web page'
                    continue
                raw, enc = r.read(3_000_000), (r.headers.get('Content-Encoding') or '').lower()
                if enc == 'gzip':
                    raw = zlib.decompressobj(31).decompress(raw, 6_000_000)
                elif enc == 'deflate':
                    raw = zlib.decompressobj().decompress(raw, 6_000_000)
                page = parse_page(raw.decode(r.headers.get_content_charset() or 'utf-8', 'replace'), r.geturl())
        except urllib.error.HTTPError as e:
            why = f'refused ({e.code})'
            if e.code in (403, 429, 503):
                break                                                     # a wall: other spellings will not help
            continue
        except Exception as e:
            msg = str(e).lower()
            why = ('no such website' if 'nodename' in msg or 'not known' in msg or 'getaddrinfo' in msg
                   else 'timed out' if 'timed out' in msg else 'could not connect')
            continue
        if len(page['text']) < MIN_TEXT and not page['emails']:
            return None, 'almost no text (needs a browser)'
        if len(page['text']) < 2500 and WALL.search(page['title'] + ' ' + page['text']):
            return None, 'a "checking your browser" page'
        return page, None
    return None, why


def _chunk(keys):
    import warnings
    warnings.simplefilter('ignore')
    with cf.ThreadPoolExecutor(40) as ex:
        return list(zip(keys, ex.map(read_page_here, keys)))


class Pages:
    """Page text, saved by 'acme.com' or 'acme.com/about'. This computer reads them first, which is free. The ones it
    cannot read go through Parallel, 20 pages a call, when there is a PARALLEL_API_KEY."""
    def __init__(self, cache):
        self.cache, self.key, self.limiter = cache, os.environ.get('PARALLEL_API_KEY', ''), Limiter(9.5, 'Parallel')
        self.free, self.paid, self.why, self.unread = 0, 0, collections.Counter(), 0

    def get(self, key):
        return self.cache.get('page', key) or {}

    def read(self, keys, label):
        keys = list(dict.fromkeys(k for k in keys if k))
        def wanted(k):
            p = self.cache.get('page', k)                         # a page that failed is tried again after an hour
            return p is None or bool(p.get('failed') and time.time() - p['failed'] > 3600)
        todo = [k for k in keys if wanted(k)]
        if len(todo) < len(keys):
            print(f'    {len(keys) - len(todo)} {label} already saved from an earlier run')
        chunks, left, done, t0 = [todo[i:i + 80] for i in range(0, len(todo), 80)], [], 0, time.time()
        if chunks:
            with cf.ProcessPoolExecutor(max(1, min(8, os.cpu_count() or 4, len(chunks))),
                                        mp_context=multiprocessing.get_context('spawn')) as ex:
                for fut in cf.as_completed([ex.submit(_chunk, c) for c in chunks]):
                    for k, (page, why) in fut.result():
                        done += 1
                        if page:
                            self.cache.put('page', k, page)
                            self.free += 1
                        else:
                            self.why[why] += 1
                            left.append((k, why))
                    print(f'    {label} read from this computer: {done}/{len(todo)}  ({time.time() - t0:.0f}s)', end='\r', flush=True)
            print()
        gone = sum(1 for _, why in left if why == 'no such website')
        if gone >= 10 and gone > len(todo) * 0.6:
            raise Stop('This computer could not find most of these websites. It looks like the internet connection is down.')
        # a name that does not exist will not exist for Parallel either
        paid = [k for k, why in left if why != 'no such website']
        for k, why in left:
            if why == 'no such website':
                self.cache.put('page', k, {'text': '', 'links': [], 'emails': [], 'src': '', 'why': why, 'failed': time.time()})
        if paid and not self.key:
            self.unread += len(paid)
            print(f'    {len(paid)} could not be read from here. With a PARALLEL_API_KEY in .env they would be tried again (about ${len(paid) / 1000:.2f}).')
            return
        if paid:
            pool(self._parallel, [paid[i:i + 20] for i in range(0, len(paid), 20)], 30, f'{label} read by Parallel, in batches of 20')

    def _parallel(self, keys):
        status, d = call('POST', 'https://api.parallel.ai/v1/extract', {'x-api-key': self.key}, self.limiter, {
            'urls': [f'https://{k}' for k in keys],
            'advanced_settings': {'full_content': {'max_chars_per_result': MAX_TEXT}, 'links': True, 'fetch_policy': {'timeout_seconds': 20}}},
            timeout=180, tries=4)
        if status in (401, 402, 403):
            raise Stop(f'Parallel refused the request (HTTP {status}). 402 means the balance is empty.')
        if status != 200:
            self.unread += len(keys)
            return
        norm = lambda u: re.sub(r'^www\.', '', u.lower().split('://')[-1].split('#')[0]).rstrip('/')
        got = {norm(x.get('url', '')): x for x in d.get('results') or []}
        for k in keys:
            x = got.get(norm(k)) or {}
            text = x.get('full_content') or ''
            self.cache.put('page', k, {'title': x.get('title') or '', 'text': text, 'links': (x.get('links') or [])[:400],
                                       'emails': find_emails(text, text), 'host': k.split('/')[0], 'src': 'Parallel' if text else '', 'why': '' if text else 'could not be read',
                                       **({} if text else {'failed': time.time()})})
            self.paid += 1


# ------------------------------------------------------------------------------------------------ asking Claude to read
def claude_path():
    """Claude Code is the model here, so there is no extra key to buy. Found on your PATH, or inside the VS Code extension."""
    for p in (os.environ.get('CLAUDE_CODE_EXECPATH'), shutil.which('claude')):
        if p and os.path.exists(p):
            return p
    hits = [p for folder in ('.vscode', '.cursor', '.windsurf') for p in
            (pathlib.Path.home() / folder / 'extensions').glob('anthropic.claude-code-*/resources/native-binary/claude*')]
    return str(max(hits, key=lambda p: p.stat().st_mtime)) if hits else ''


class Reader:
    """Sends short pieces of text to a small Claude model, several companies at a time, and gets answers back as data.
    Each company's answer is saved, so it is never asked twice for the same text."""
    def __init__(self, cache, system, schema, kind, model='haiku', per_call=12, workers=8):
        self.cache, self.system, self.kind, self.model, self.per_call, self.workers = cache, system, kind, model, per_call, workers
        self.schema = json.dumps({'type': 'object', 'required': ['companies'], 'properties': {'companies': {'type': 'array', 'items': {
            'type': 'object', 'required': ['id'] + list(schema), 'properties': {'id': {'type': 'integer'}, **schema}}}}})
        self.path, self.cost, self.failed, self.calls = claude_path(), 0.0, 0, 0
        self.lock, self.desk = threading.Lock(), tempfile.mkdtemp()       # an empty folder, so it reads nothing but what we send

    def key(self, text):
        return hash_text(self.model, self.system, self.schema, text)

    def _ask(self, batch):
        body = '\n\n'.join(f'=== COMPANY {i}\n{text}' for i, text in batch)
        try:
            r = subprocess.run([self.path, '-p', 'Answer for every company below.', '--model', self.model, '--system-prompt', self.system,
                                '--tools', '', '--setting-sources', '', '--no-session-persistence', '--output-format', 'json',
                                '--json-schema', self.schema], input=body, capture_output=True, text=True, cwd=self.desk, timeout=300)
            d = json.loads(r.stdout)
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            return None
        with self.lock:
            self.calls += 1
            self.cost += d.get('total_cost_usd') or 0
        if d.get('is_error'):
            msg = str(d.get('result') or '')
            if re.search(r'limit|credit|log ?in|auth|api key', msg, re.I):
                raise Stop(f'Claude Code answered: {msg[:200]}')
            return None
        return (d.get('structured_output') or {}).get('companies')

    def read(self, texts, label):
        """texts: {key of yours: text}. -> {key of yours: answer}. A company that got no answer is left out."""
        if not self.path:
            raise Stop('Could not find Claude Code on this computer. Install it from claude.com/claude-code, then run this again.')
        todo, answers = [], {}
        for k, t in texts.items():
            hit = self.cache.get(self.kind, self.key(t))
            if hit is None:
                todo.append(k)
            else:
                answers[k] = hit

        def one(batch):
            for attempt in range(3):
                got = self._ask([(n, texts[k]) for n, k in enumerate(batch)])
                if got is not None:
                    by_id = {a.get('id'): a for a in got}
                    for n, k in enumerate(batch):
                        if n in by_id:
                            self.cache.put(self.kind, self.key(texts[k]), by_id[n])
                            answers[k] = by_id[n]
                    return
                time.sleep(2 + 3 * attempt)
            self.failed += len(batch)
        # companies go in small batches. A batch also stays under about 30,000 tokens, because the model reads a short
        # pile better than a long one, and some models charge several times more for very long requests
        batches, size = [[]], 0
        for k in todo:
            if batches[-1] and (len(batches[-1]) >= self.per_call or size + len(texts[k]) > 120_000):
                batches.append([])
                size = 0
            batches[-1].append(k)
            size += len(texts[k])
        pool(one, [b for b in batches if b], self.workers, label)
        return answers

    def bill(self):
        return (f'{self.calls:,} calls to Claude ({self.model}). On a Claude plan they count toward your usage; at list price they '
                f'come to ${self.cost:.2f}.')


def norm_text(t):
    """Lower case, no accents, no punctuation: "José O'Brien-Díaz" -> 'jose obrien diaz'"""
    t = unicodedata.normalize('NFKD', (t or '')).encode('ascii', 'ignore').decode() if not (t or '').isascii() else (t or '')
    return re.sub(r'[^a-z0-9]+', ' ', t.lower().replace("'", '')).strip()


def quote_is_there(quote, text):
    q = norm_text(quote)
    return len(q.split()) >= 2 and f' {q} ' in f' {norm_text(text)} '


AFTER_NAME = set('jr sr ii iii iv v esq phd md dds dmd dvm cpa cfp pe mba rn np od'.split())


def name_parts(name):
    """('jane', 'roe') from 'Jane M. Roe, Jr.'. Empty strings when there is no first and last name."""
    n = re.sub(r'\(.*?\)|["“”].*?["“”]|,.*$', ' ', name or '').replace('.', ' ')
    p = [w for w in n.split() if w.lower() not in ('mr', 'mrs', 'ms', 'dr', 'miss', 'prof')]
    while len(p) > 2 and (p[-1].lower() in AFTER_NAME or (p[-1].isupper() and 1 < len(p[-1]) < 6 and not p[0].isupper())):
        p.pop()                                                  # Jane Roe MD, Jane Roe FACS
    p = [norm_text(w) for w in p]
    p = [w for w in p if len(w) > 1]
    return (p[0], p[-1]) if len(p) > 1 else ('', '')


def last_word(name):
    """The last name on its own, to look for in a quote. 'Amy Smith-Jones' -> 'jones'"""
    return (norm_text(name_parts(name)[1] or name).split() or [''])[-1]


if __name__ == '__main__':                      # python3 common.py -> which keys are set (never what they are), and is Claude Code here
    load_env()
    for k, job in (('SERPER_API_KEY', 'step 2'), ('FINDYMAIL_API_KEY', 'step 3'), ('PARALLEL_API_KEY', 'optional, step 1'), ('WIZA_API_KEY', 'optional, --wiza')):
        print(f'  {k:<18} {"set" if os.environ.get(k) else "empty":<6} {job}')
    print(f'  Claude Code        {"found" if claude_path() else "not found: install it from claude.com/claude-code"}')
