import datetime as dt, gzip, json, unittest
from pathlib import Path
import collector as c

SOURCE={'name':'Example','primary':'https://energy.example.com/news','alternatives':[],'peer':False}
class CollectorTests(unittest.TestCase):
    def test_pub_date(self):
        self.assertEqual(c.publication('2026-12-23'),('2026-12-23',''))
        self.assertEqual(c.publication('2026-12-22T20:00:00Z')[0],'2026-12-23')
        self.assertEqual(c.publication('2026-12-23T09:15:00'),('2026-12-23',''))
        self.assertIsNone(c.publication('yesterday'))
    def test_dedup_url(self):
        self.assertEqual(c.canonical('https://energy.example.com/a?utm_source=x&x=1#ref'),'https://energy.example.com/a?x=1')
        self.assertIsNone(c.canonical('javascript:alert(1)'))
    def test_feed(self):
        body=b'''<rss version="2.0"><channel><language>en</language><item><title>Company approves major new offshore wind project</title><link>https://energy.example.com/news/test</link><pubDate>Wed, 23 Dec 2026 08:00:00 GMT</pubDate></item><item><title>Company approves another offshore wind project</title><link>https://energy.example.com/news/no-date</link></item></channel></rss>'''
        r,d=c.parse_feed(body,SOURCE['primary'],SOURCE,'2026-12-17','2026-12-23')
        self.assertEqual(len(r),1);self.assertEqual(d,['2026-12-23'])
    def test_html(self):
        body=b'''<html lang="en"><head><meta property="og:title" content="Company approves major new offshore wind project"><meta property="article:published_time" content="2026-12-23"><link rel="canonical" href="https://energy.example.com/news/test"><meta property="article:modified_time" content="2026-12-24"></head></html>'''
        r,d,feeds,links=c.parse_html(body,SOURCE['primary'],SOURCE,'2026-12-17','2026-12-23')
        self.assertEqual(len(r),1);self.assertEqual(r[0][4],'')
    def test_modify_date_not_publication(self):
        body=b'<html lang="en"><head><meta property="og:title" content="Company approves major new offshore wind project"><meta property="article:modified_time" content="2026-12-23"></head></html>'
        r,*_=c.parse_html(body,SOURCE['primary'],SOURCE,'2026-12-17','2026-12-23')
        self.assertEqual(r,[])
    def test_market_reports_and_topic_pages_excluded(self):
        for title in ['Natural Gas Spot Prices, December 22, 2026','Gas and LNG Markets, Dec. 22, 2026','Falling energy prices, reversal in global rate hikes could limit further RBI rate hikes','LNG Market Evolution Quarterly, Q4 26','Gas Needed to Replace Offline Nuclear Capacity, December 22, 2026','Renewable Energy, December 22, 2026','Oil prices to fall in 2027 but volatility here to stay']:
            self.assertFalse(c.eligible(title,SOURCE), title)
        self.assertFalse(c.article_url('https://energy.example.com/topics/increase-energy-production',SOURCE))
        self.assertTrue(c.eligible('Company approves major new offshore wind project',SOURCE))
    def test_non_english(self):
        self.assertFalse(c.english('Un proyecto de energia solar en construccion','es'))
    def test_seed_and_no_fresh_result(self):
        sources=json.loads((c.ROOT/'sources.json').read_text());names=[s['name'] for s in sources]
        snap=c.load_snapshot(Path('/nonexistent/snapshot.json'))
        c.validate(snap,names);self.assertEqual(len(names),31);self.assertGreater(len(snap['articles']),2600)
        result=c.merge(snap,[(names[0],[],'Unavailable',['test failure'],False)],sources,'2026-12-23T08:00:00Z','2026-12-17','2026-12-23')
        self.assertEqual(result['edition']['updatedAt'],snap['edition']['updatedAt'])
        self.assertEqual(len(result['articles']),len(snap['articles']))
        self.assertFalse(result['run']['freshEvidence'])
        c.validate(result,names)
    def test_new_peer(self):
        sources=json.loads((c.ROOT/'sources.json').read_text());peer=next(s for s in sources if s['name']=='Eni')
        snap=c.load_snapshot(Path('/nonexistent/snapshot.json'))
        row=['2026-12-23','Eni starts major new gas project','https://www.eni.com/en-IT/media/example-pilot-test.html','Eni','','Oil & Gas']
        res=c.merge(snap,[('Eni',[row],'Limited',['test evidence'],True)],sources,'2026-12-23T08:00:00Z','2026-12-17','2026-12-23')
        self.assertEqual(len(res['articles']),len(snap['articles'])+1)
        self.assertEqual(res['run']['added'],1)
        self.assertIn('Pilot rules',next(x for x in res['articles'] if x[2]==row[2])[6]['reason'])
if __name__=='__main__':unittest.main()
