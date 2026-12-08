import base64
import hmac
import html
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from scanner import MARKETS, connect, scan

DB = os.getenv('DB_PATH', './data/scanner.db')
USER = os.getenv('ADMIN_USER', 'admin')
PASSWORD = os.getenv('ADMIN_PASSWORD', '')


def esc(value):
    return html.escape(str(value), quote=True)


def dashboard():
    with connect(DB) as db:
        counts = db.execute('SELECT market,kind,count(*) AS n FROM items WHERE present=1 GROUP BY market,kind').fetchall()
        events = db.execute('SELECT * FROM events ORDER BY id DESC LIMIT 100').fetchall()
        runs = db.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 21').fetchall()
    lookup = {(r['market'],r['kind']):r['n'] for r in counts}
    markets = ''.join(f'<tr><td>{code}</td><td>{esc(host)}</td>'+''.join(f'<td>{lookup.get((code,k),0)}</td>' for k in ('product','recipe','article'))+'</tr>' for code,(host,_,_) in MARKETS.items())
    event_rows = ''.join(f'<tr><td>{esc(r["created"])}</td><td>{esc(r["market"])}</td><td>{esc(r["event"])}</td><td>{esc(json.loads(r["payload"]).get("title"))}</td><td>{esc(r["state"])}</td></tr>' for r in events)
    run_rows = ''.join(f'<tr><td>{esc(r["created"])}</td><td>{esc(r["market"])}</td><td>{esc(r["kind"])}</td><td>{esc(r["status"])}</td><td>{r["count"]}</td><td>{esc(r["detail"])}</td></tr>' for r in runs)
    return f'''<!doctype html><html lang="sk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Foodland Social Publisher</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f5f7f5;color:#182a22;font:15px system-ui,sans-serif}}header{{background:#154b38;color:white;padding:28px 5vw}}h1{{margin:0;font-size:26px}}main{{max-width:1180px;margin:auto;padding:24px}}section{{background:white;border:1px solid #dce5df;border-radius:12px;padding:20px;margin-bottom:20px;overflow:auto}}table{{border-collapse:collapse;width:100%;min-width:500px}}th,td{{padding:12px;text-align:left;border-bottom:1px solid #e8eee9}}th{{color:#527263;font-size:12px;text-transform:uppercase}}button{{background:#147345;color:white;border:0;border-radius:8px;padding:12px 20px;font-weight:600;cursor:pointer}}.badge{{background:#e8f4e8;color:#166534;border-radius:20px;padding:6px 12px;font-weight:600}}.muted{{color:#64776c}}h2{{margin:0 0 16px;font-size:19px}}
    </style><header><h1>Foodland Social Publisher</h1><p>Content Scanner v0.1 · bezpečný testovací režim</p></header><main><section><span class="badge">Publikovanie vypnuté</span><p class="muted">Prvá kontrola vytvorí základ katalógu. Nové záznamy sa následne evidujú na kontrolu.</p><form method="post" action="/scan"><button>Spustiť kontrolu</button></form></section><section><h2>Jazykové mutácie</h2><table><thead><tr><th>Trh</th><th>Doména</th><th>Produkty</th><th>Recepty*</th><th>Články*</th></tr></thead><tbody>{markets}</tbody></table><p class="muted">* Kandidáti z výpisov, vyžadujú redakčnú kontrolu.</p></section><section><h2>História zistených zmien</h2><table><thead><tr><th>Čas UTC</th><th>Trh</th><th>Udalosť</th><th>Obsah</th><th>Stav</th></tr></thead><tbody>{event_rows or '<tr><td colspan="5">Zatiaľ bez zmien.</td></tr>'}</tbody></table></section><section><h2>Posledné kontroly</h2><table><thead><tr><th>Čas UTC</th><th>Trh</th><th>Typ</th><th>Stav</th><th>Počet</th><th>Detail</th></tr></thead><tbody>{run_rows or '<tr><td colspan="6">Zatiaľ bez kontrol.</td></tr>'}</tbody></table></section></main></html>'''


class Handler(BaseHTTPRequestHandler):
    def authorized(self):
        expected = 'Basic ' + base64.b64encode(f'{USER}:{PASSWORD}'.encode()).decode()
        if hmac.compare_digest(self.headers.get('Authorization',''),expected):
            return True
        self.send_response(401)
        self.send_header('WWW-Authenticate','Basic realm="Foodland"')
        self.end_headers()
        return False
    def respond(self, code, body, content_type='text/plain; charset=utf-8'):
        data = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path=='/health':
            self.respond(200,'ok')
        elif self.authorized():
            if self.path=='/': self.respond(200,dashboard(),'text/html; charset=utf-8')
            else: self.respond(404,'Not found')
    def do_POST(self):
        if not self.authorized(): return
        if self.path!='/scan':
            self.respond(404,'Not found'); return
        # Reject cross-origin browser submissions.
        if self.headers.get('Sec-Fetch-Site') not in ('same-origin', 'none'):
            self.respond(403,'Forbidden'); return
        threading.Thread(target=scan,args=(DB,),daemon=True).start()
        self.send_response(303)
        self.send_header('Location','/')
        self.end_headers()


def scheduler():
    interval = max(300,int(os.getenv('SCAN_INTERVAL_SECONDS','1800')))
    stop = threading.Event()
    while True:
        scan(DB)
        stop.wait(interval)


if __name__=='__main__':
    if len(PASSWORD)<16:
        raise SystemExit('ADMIN_PASSWORD must contain at least 16 characters')
    with connect(DB): pass
    if os.getenv('AUTO_SCAN','true').lower()=='true':
        threading.Thread(target=scheduler,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Handler).serve_forever()
