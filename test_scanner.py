import tempfile
import unittest
from pathlib import Path
from scanner import connect, parse_feed, parse_listing, reconcile

HOST='https://www.foodland.sk'

def feed(*ids):
    return ('<rss xmlns:g="http://base.google.com/ns/1.0"><channel>'+''.join(f'<item><g:id>{i}</g:id><title>Test</title><link>{HOST}/produkt/{i}/</link><g:image_link>{HOST}/img.jpg</g:image_link><g:price>1 EUR</g:price><g:availability>in_stock</g:availability></item>' for i in ids)+'</channel></rss>').encode()

class ScannerTests(unittest.TestCase):
    def test_baseline_and_new(self):
        with tempfile.TemporaryDirectory() as d:
            with connect(Path(d)/'db') as db:
                reconcile(db,'SK','product',parse_feed(feed('FL_1'),HOST))
                self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
                records=parse_feed(feed('FL_1','FL_2'),HOST)
                reconcile(db,'SK','product',records)
                reconcile(db,'SK','product',records)
                self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],1)
                records['FL_2']['price']='2 EUR'
                reconcile(db,'SK','product',records)
                self.assertEqual(db.execute('SELECT event FROM events ORDER BY id DESC').fetchone()[0],'price_changed')
    def test_duplicate(self):
        with self.assertRaises(ValueError): parse_feed(feed('FL_1','FL_1'),HOST)
    def test_empty(self):
        with self.assertRaises(ValueError): parse_feed(feed(),HOST)
    def test_listing(self):
        records=parse_listing(b'<a href="/recepty/test/">Recipe</a><a href="/recepty/page2/">Next</a><a href="https://example.com/recepty/test/">Other</a>',HOST,'/recepty/')
        self.assertEqual(list(records),[HOST+'/recepty/test/'])
    def test_partial_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            with connect(Path(d)/'db') as db:
                reconcile(db,'SK','product',parse_feed(feed('FL_1','FL_2','FL_3'),HOST))
                with self.assertRaises(ValueError): reconcile(db,'SK','product',parse_feed(feed('FL_1'),HOST))
                self.assertEqual(db.execute('SELECT sum(present) FROM items').fetchone()[0],3)

if __name__=='__main__': unittest.main()
