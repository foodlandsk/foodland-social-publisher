"""Foodland Content Scanner v0.1 — read-only sources, no social publishing."""
import datetime as dt
import json
import os
import sqlite3
import threading
import urllib.request
import urllib.parse
import urllib.robotparser
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

MARKETS = {
    'SK': ('https://www.foodland.sk', '/recepty/', '/blog/'),
    'CZ': ('https://www.foodland-express.cz', '/recepty/', '/blog/'),
    'PL': ('https://www.foodland-express.pl', '/przepisy/', '/bloga/'),
    'HU': ('https://www.foodland.hu', '/receptek/', '/blog/'),
    'AT': ('https://www.foodland.at', '/rezepte/', '/blog/'),
    'EN': ('https://www.foodland-express.com', '/recipes/', '/blog/'),
    'VI': ('https://vn.foodland.sk', '/cong-thuc-mon-an/', '/blog/'),
}
NS = {'g': 'http://base.google.com/ns/1.0'}
AGENT = 'FoodlandSocialPublisher/0.1'
LOCK = threading.Lock()
MAX_BYTES = 30_000_000


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS items (market TEXT, kind TEXT, id TEXT,
      payload TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
      present INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(market,kind,id));
    CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, market TEXT,
      kind TEXT, item_id TEXT, event TEXT, payload TEXT, created TEXT,
      state TEXT NOT NULL DEFAULT 'review');
    CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, market TEXT,
      kind TEXT, status TEXT, count INTEGER, detail TEXT, created TEXT);
    ''')
    return db


def allowed_url(url, host):
    p = urllib.parse.urlsplit(url)
    return p.scheme == 'https' and p.netloc == urllib.parse.urlsplit(host).netloc and not p.username


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_url(newurl, req.full_url):
            raise ValueError('Redirect outside configured host')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, host):
    if not allowed_url(url, host):
        raise ValueError('Invalid source host')
    opener = urllib.request.build_opener(SameHostRedirect())
    with opener.open(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=30) as res:
        data = res.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Source exceeds size limit')
    return data


def fetch(url, host):
    robots = urllib.robotparser.RobotFileParser()
    robots.parse(download(host + '/robots.txt', host).decode('utf-8', 'replace').splitlines())
    if not robots.can_fetch(AGENT, url):
        raise ValueError('Source disallowed by robots.txt')
    return download(url, host)


def parse_feed(data, host):
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('DTD and entities prohibited')
    root = ET.fromstring(data)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('Expected RSS channel')
    result = {}
    for item in root.findall('channel/item'):
        def val(key):
            return (item.findtext(key, default='', namespaces=NS) or '').strip()
        record = {k: val(t) for k,t in {
            'id':'g:id','title':'title','description':'description','url':'link',
            'image':'g:image_link','price':'g:price','sale_price':'g:sale_price',
            'availability':'g:availability','brand':'g:brand','gtin':'g:gtin',
            'category':'g:product_type'}.items()}
        record['images'] = [x.text.strip() for x in item.findall('g:additional_image_link', NS) if x.text]
        if not all(record[k] for k in ('id','title','url','image','price')) or not allowed_url(record['url'], host):
            raise ValueError('Invalid required product fields')
        if record['id'] in result:
            raise ValueError('Duplicate product ID')
        result[record['id']] = record
    if not result:
        raise ValueError('Empty feed')
    return result


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.current = None
        self.meta = {}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a' and a.get('href'):
            self.current = [a['href'], []]
        if tag == 'meta' and a.get('content'):
            self.meta[a.get('property') or a.get('name') or ''] = a['content']
    def handle_data(self, data):
        if self.current:
            self.current[1].append(data)
    def handle_endtag(self, tag):
        if tag == 'a' and self.current:
            self.links.append((self.current[0], ' '.join(' '.join(self.current[1]).split())))
            self.current = None


def parse_listing(data, host, prefix):
    parser = Links()
    parser.feed(data.decode('utf-8', 'replace'))
    result = {}
    for href, title in parser.links:
        url = urllib.parse.urljoin(host + prefix, href)
        p = urllib.parse.urlsplit(url)
        suffix = p.path[len(prefix):].strip('/') if p.path.startswith(prefix) else ''
        if not allowed_url(url, host) or not suffix or '/' in suffix or suffix.startswith('page') and suffix[4:].isdigit():
            continue
        clean = host + p.path.rstrip('/') + '/'
        if clean not in result or len(title) > len(result[clean]['title']):
            result[clean] = {'id':clean,'url':clean,'title':title or suffix,'classification':'candidate'}
    if not result:
        raise ValueError('No listing candidates; check parser')
    return result


def reconcile(db, market, kind, records):
    stamp = now()
    with db:
        previous = {r['id']:r for r in db.execute('SELECT * FROM items WHERE market=? AND kind=?',(market,kind))}
        baseline = not db.execute("SELECT 1 FROM runs WHERE market=? AND kind=? AND status='ok'",(market,kind)).fetchone()
        active = sum(r['present'] for r in previous.values())
        if kind == 'product' and active and len(records) < active * .8:
            raise ValueError('Feed count fell by over 20%; snapshot rejected')
        for key, rec in records.items():
            old = previous.get(key)
            payload = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            events = []
            if not old and not baseline:
                events.append('new_product' if kind=='product' else 'new_content_candidate')
            elif old and kind=='product':
                before = json.loads(old['payload'])
                if not old['present']:
                    events.append('returned_to_feed')
                if before.get('price') != rec.get('price') or before.get('sale_price') != rec.get('sale_price'):
                    events.append('price_changed')
                if before.get('availability') != rec.get('availability'):
                    events.append('availability_changed')
                if any(before.get(k)!=rec.get(k) for k in ('title','description','image')):
                    events.append('content_changed')
            db.execute('''INSERT INTO items VALUES(?,?,?,?,?,?,1)
                ON CONFLICT(market,kind,id) DO UPDATE SET payload=excluded.payload,last_seen=excluded.last_seen,present=1''',
                (market,kind,key,payload,stamp,stamp))
            for event in events:
                db.execute('INSERT INTO events(market,kind,item_id,event,payload,created) VALUES(?,?,?,?,?,?)',
                           (market,kind,key,event,payload,stamp))
        if kind=='product':
            for key, old in previous.items():
                if key not in records and old['present']:
                    db.execute('UPDATE items SET present=0 WHERE market=? AND kind=? AND id=?',(market,kind,key))
        db.execute('INSERT INTO runs(market,kind,status,count,detail,created) VALUES(?,?,?,?,?,?)',
                   (market,kind,'ok',len(records),'baseline' if baseline else 'scan',stamp))


def scan(path, market=None):
    if not LOCK.acquire(blocking=False):
        return False
    try:
        with connect(path) as db:
            for code,(host,recipes,blog) in MARKETS.items():
                if market and code!=market: continue
                if code not in os.getenv('MARKETS_ENABLED','SK').split(','): continue
                for kind, source in [('product',os.getenv('FEED_URL_'+code)),('recipe',host+recipes),('article',host+blog)]:
                    if not source: continue
                    try:
                        data = fetch(source,host)
                        records = parse_feed(data,host) if kind=='product' else parse_listing(data,host,recipes if kind=='recipe' else blog)
                        reconcile(db,code,kind,records)
                    except Exception as exc:
                        # Do not log source URLs or potentially secret feed path.
                        with db:
                            db.execute('INSERT INTO runs(market,kind,status,count,detail,created) VALUES(?,?,?,?,?,?)',
                                       (code,kind,'error',0,type(exc).__name__,now()))
    finally:
        LOCK.release()
    return True
