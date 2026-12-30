import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import collector as c

S={'name':'Example','primary':'https://example.com/feed/','alternatives':[],'peer':False}
START,END='2026-12-17','2026-12-23'
OLD='2026-12-16'; NOW='2026-12-23'
STAMP='2026-12-23T10:00:00Z'
URL='https://example.com/news/project'
TITLE='Company approves a major new offshore wind project'
def feed(items):
    return ('<rss version="2.0"><channel><language>en</language>'+''.join(
        '<item><title>'+title+'</title><link>'+url+'</link>'+('<pubDate>'+date+'</pubDate>' if date else '')+'</item>' for title,url,date in items)+'</channel></rss>').encode()
def run(body,source=S,existing=()):
    with patch('collector.fetch',return_value=(body,source['primary'])):
        return c.source_run(source,START,END,set(existing),'')
def blocked(url):
    return HTTPError(url,403,'Forbidden',{},None)

class CoverageTests(unittest.TestCase):
    def test_quiet_feed_is_checked_with_zero_news(self):
        result=run(feed([(TITLE,URL,OLD)]))
        self.assertEqual(result[2],'Checked')
        self.assertEqual(result[1],[])
        self.assertTrue(result[4])
        self.assertIn('no new eligible headlines',' '.join(result[3]))
    def test_new_irrelevant_article_is_not_a_failed_check(self):
        result=run(feed([('Oil prices fall in daily trading',URL,NOW),(TITLE,URL+'-old',OLD)]))
        self.assertEqual(result[2],'Checked')
        self.assertEqual(result[1],[])
    def test_known_article_does_not_make_source_limited(self):
        result=run(feed([(TITLE,URL,NOW),(TITLE,URL+'-old',OLD)]),existing=[URL])
        self.assertEqual(result[2],'Checked')
        self.assertEqual(len(result[1]),1)
        self.assertIn('0 previously unseen',' '.join(result[3]))
    def test_truncated_feed_at_inclusive_boundary_is_limited(self):
        result=run(feed([(TITLE,URL,START)]))
        self.assertEqual(result[2],'Limited')
    def test_empty_and_malformed_or_unsorted_feed_are_not_checked(self):
        for items in [[],[(TITLE,URL,OLD),(TITLE,URL+'-undated','')],[(TITLE,URL,OLD),(TITLE,URL+'-new',NOW)]]:
            self.assertEqual(run(feed(items))[2],'Limited')
    def test_reachable_blank_or_challenge_is_unavailable(self):
        self.assertEqual(run(b'<html><title>Access denied</title><p>Verify you are human</p></html>')[2],'Unavailable')
    def test_blocked_source_unavailable(self):
        with patch('collector.fetch',side_effect=blocked(S['primary'])):
            result=c.source_run(S,START,END,set(),'')
        self.assertEqual(result[2],'Unavailable')
        self.assertFalse(result[4])
    def test_failed_required_route_is_limited_not_checked(self):
        s={**S,'alternatives':['https://example.com/second-feed']}
        def fetch(u,**kwargs):
            if u==S['primary']:return feed([(TITLE,URL,OLD)]),u
            raise blocked(u)
        with patch('collector.fetch',side_effect=fetch):
            r=c.source_run(s,START,END,set(),'')
        self.assertEqual(r[2],'Limited')
    def test_designated_official_feed_can_cover_redundant_blocked_listing(self):
        f='https://example.com/feed/'
        s={**S,'primary':'https://example.com/news/','alternatives':[f],'coverage_inventory':[f]}
        def fetch(u,**kwargs):
            if u==f:return feed([(TITLE,URL,OLD)]),u
            raise blocked(u)
        with patch('collector.fetch',side_effect=fetch):
            r=c.source_run(s,START,END,set(),'')
        self.assertEqual(r[2],'Checked')
        self.assertIn('designated official inventory',' '.join(r[3]))
    def test_designated_multi_feed_requires_every_feed(self):
        f='https://example.com/feed/'
        s={**S,'alternatives':['https://example.com/second-feed'],'coverage_inventory':[f,'https://example.com/second-feed']}
        def fetch(u,**kwargs):
            if u==f:return feed([(TITLE,URL,OLD)]),u
            raise blocked(u)
        with patch('collector.fetch',side_effect=fetch):
            r=c.source_run(s,START,END,set(),'')
        self.assertEqual(r[2],'Limited')
    def test_generic_homepage_cannot_certify_news_inventory(self):
        s={**S,'primary':'https://example.com/'}
        body=b'<html lang="en"><article><time datetime="2026-12-22"></time><a href="/news/one">Company expands a major offshore wind project</a></article><article><time datetime="2026-12-16"></time><a href="/news/two">Company approves a major offshore wind project</a></article></html>'
        self.assertEqual(run(body,s)[2],'Limited')
        self.assertEqual(run(body,{**S,'primary':'https://example.com/news/'})[2],'Checked')
    def test_undated_eligible_candidate_cannot_certify_listing(self):
        s={**S,'primary':'https://example.com/news/'}
        body=b'<html lang="en"><article><time datetime="2026-12-22"></time><a href="/news/one">Company expands a major offshore wind project</a></article><article><time datetime="2026-12-16"></time><a href="/news/two">Company approves a major offshore wind project</a></article><h2><a href="/news/three">Company announces a major offshore wind project</a></h2></html>'
        def fetch(u,**kwargs):
            return (body,u) if u==s['primary'] else (b'<html><h1>Company announces a major offshore wind project</h1></html>',u)
        with patch('collector.fetch',side_effect=fetch):
            self.assertEqual(c.source_run(s,START,END,set(),'')[2],'Limited')
    def test_route_cap_does_not_certify(self):
        alternatives=[f'https://example.com/feed{i}/' for i in range(6)]
        s={**S,'alternatives':alternatives}
        r=run(feed([(TITLE,URL,OLD)]),s)
        self.assertEqual(r[2],'Limited')
        self.assertIn('2 unvisited route(s)',' '.join(r[3]))
    def test_checked_window_records_zero_new_and_advances_timestamp(self):
        sources=json.loads((c.ROOT/'sources.json').read_text());snap=c.load_snapshot(Path('/nonexistent/snapshot.json'))
        n=sources[0]['name']
        r=c.merge(snap,[(n,[],'Checked',['certified quiet feed'],True)],sources,STAMP,START,END)
        self.assertEqual(r['edition']['updatedAt'],STAMP)
        self.assertEqual(r['edition']['sourceOutcomes'][n]['newArticles'],0)
        self.assertEqual(r['edition']['sourceOutcomes'][n]['status'],'Checked')
        self.assertTrue(r['run']['freshEvidence'])
        c.validate(r,[s['name'] for s in sources])
    def test_checked_reconciles_only_current_generic_backlog(self):
        prior={'pending':[{'route':'pilot full-inventory reconciliation','from':'2026-12-10','to':'2026-12-22','attempts':4},{'route':'separate access gap','from':START,'to':END}]}
        v=json.loads(c.preserve_retry('RETRY_STATE='+json.dumps(prior),START,END,STAMP,checked=True).split('RETRY_STATE=')[1])
        self.assertEqual(v['lastSuccessfulDiscoveryAt'],STAMP)
        self.assertEqual(v['pending'][0]['to'],OLD)
        self.assertEqual(v['pending'][1]['route'],'separate access gap')
    def test_index_not_needed_for_checked_source(self):
        source={'name':'Reuters Energy','primary':'https://www.reuters.com/business/energy/'}
        result=[('Reuters Energy',[],'Checked',[],True)]
        with patch('collector.fetch') as fetch:
            self.assertEqual(c.public_index_fallback(result,[source],START,END,set()),result)
            fetch.assert_not_called()

if __name__=='__main__':unittest.main()
