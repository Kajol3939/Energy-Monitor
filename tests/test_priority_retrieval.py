import datetime as dt
import json
import unittest
from unittest.mock import patch
import collector as c
from priority_retrieval import allocate_search, candidate_order, search_query

S={s['name']:s for s in json.loads((c.ROOT/'sources.json').read_text())}
START,END='2026-12-17','2026-12-23'
def parse(name,body,url=None,**kwargs):
    return c.parse_html(body.encode(),url or S[name]['primary'],S[name],START,END,**kwargs)

class PriorityTests(unittest.TestCase):
    def test_rwe_visible_date_and_no_cross_card_date(self):
        body='''<html lang="en"><main>
        <div><p>22.12.2026</p><a href="/en/press/rwe-ag/2026-12-22-rwe-further-increases-stake-in-amprion/">RWE further increases its stake in Amprion and expands investment</a></div>
        <div><a href="/en/press/rwe-ag/2026-12-18-another-project/">RWE announces another major power project</a></div></main></html>'''
        rows,dates,_,candidates=parse('RWE',body)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0][0],'2026-12-22')
        self.assertEqual(len(candidates),2)
    def test_eni_visible_date(self):
        body='''<html lang="en"><div><span>17 December 2026 - 10:00 AM CET</span>
        <a href="/en-IT/media/news/2026/12/eni-rovuma-project.html">Eni signs a cooperation agreement on major floating LNG project</a></div></html>'''
        rows,*_=parse('Eni',body)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0][0],START)
    def test_iberdrola_visible_date(self):
        rows,*_=parse('Iberdrola','''<html lang="en"><article><div>December 21, 2026</div><h2><a href="/press-room/news/detail/grid-project">Iberdrola launches a major power grid expansion project</a></h2></article></html>''')
        self.assertEqual(len(rows),1)
    def test_chevron_investor_release_date(self):
        rows,*_=parse('Chevron','''<html lang="en"><table><tr><td>12/21/26</td><td><a href="/news-releases/news-release-details/chevron-announces-investment">Chevron announces investment in new natural gas projects</a></td></tr></table></html>''','https://chevroncorp.gcs-web.com/news-releases/')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0][0],'2026-12-21')
    def test_article_only_does_not_ingest_related_news(self):
        rows,*_=parse('Eni','''<html lang="en"><script type="application/ld+json">{"@type":"NewsArticle","headline":"Eni approves a major gas project","datePublished":"2026-12-23","url":"https://www.eni.com/en-IT/media/news/2026/12/related-story.html"}</script><h1>Eni announces new gas supply agreement</h1></html>''','https://www.eni.com/en-IT/media/news/2026/12/target-story.html',article_only=True)
        self.assertEqual(rows,[])
    def test_no_date_from_headline_or_modified(self):
        rows,*_=parse('Iberdrola','''<html lang="en"><div><a href="/press-room/news/detail/project">Iberdrola will build new solar project by December 21, 2026</a></div></html>''')
        self.assertEqual(rows,[])
    def test_source_specific_paths(self):
        for name,url in [('Upstream','https://www.upstreamonline.com/field_development'),('Upstream','https://www.upstreamonline.com/podcast/something'),('Eni','https://www.eni.com/en-IT/media/news.html'),('Renewables Now','https://renewablesnow.com/news/'),('reNEWS','https://renews.biz/podcasts/weekly-offshore-wind-podcast/'),('Bloomberg Energy','https://www.bloomberg.com/news/audio/2026-12-22/energy-outlook')]:
            self.assertFalse(c.article_url(url,S[name],strict=True),(name,url))
        self.assertTrue(c.article_url('https://www.renews.biz/?p=86598',S['reNEWS'],strict=True))
    def test_sodir_permit(self):
        url='https://www.sodir.no/en/whats-new/news/drilling-permits/2026/permit-for-wellbore/'
        self.assertIsNotNone(c.build_row('Drilling permit for wellbore 34/10-C-37 A',url,'2026-12-22','en',S['Norwegian Offshore Directorate'],START,END))
    def test_pagination_discovery(self):
        _,_,routes,_=parse('Renewables Now','''<html><link rel="alternate" type="application/rss+xml" href="/feeds/wind.xml"><a href="/news?page=2" rel="next">Next</a><a href="https://example.com/rss/">RSS</a></html>''')
        self.assertIn('https://renewablesnow.com/feeds/wind.xml',routes)
        self.assertIn('https://renewablesnow.com/news?page=2',routes)
        self.assertFalse(any('example.com' in r for r in routes))
    def test_permalinks_and_budget(self):
        url='https://www.reuters.com/business/energy/major-gas-project-approved-2026-12-22/'
        rows,*_=parse('Reuters Energy',f'<html lang="en"><a href="{url}">Company approves a major natural gas project</a></html>')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0][0],'2026-12-22')
        state={};day=dt.date(2026,12,23);first=[]
        for _ in range(40):
            selected,state=allocate_search(list(S.values()),state,day,True)
            first.extend(selected)
        self.assertEqual(len(first),30);self.assertGreaterEqual(len(set(first)),18)
        self.assertEqual(len(allocate_search(list(S.values()),state,day,False)[0]),0)
        self.assertIn(' OR ',search_query(S['Reuters Energy']))
    def test_index_uses_permalinks_never_seen_date(self):
        results=[(n,[],'Unavailable',[],False) for n in ['Reuters Energy','Upstream']]
        index={'articles':[{'url':'https://www.reuters.com/business/energy/gas-project-approved-2026-12-22/','title':'Company approves a major natural gas project','seendate':'20261223T120000Z'},{'url':'https://www.upstreamonline.com/exploration/company-discovers-gas/2-1-2092906','title':'Company discovers major offshore natural gas field','seendate':'20261223T120000Z'}]}
        with patch('collector.fetch',side_effect=[(json.dumps(index).encode(),'https://api.gdeltproject.org'),(b'<html lang="en"><h1>Company discovers major offshore natural gas field</h1></html>',index['articles'][1]['url'])]):
            out=c.public_index_fallback(results,list(S.values()),START,END,set())
        self.assertEqual(len(out[0][1]),1);self.assertEqual(out[0][1][0][0],'2026-12-22')
        self.assertEqual(out[1][1],[])

if __name__=='__main__':unittest.main()
