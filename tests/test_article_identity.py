import json
import shutil
import subprocess
import unittest
from pathlib import Path
from article_identity import consolidate, identity, publisher_id
from event_grouping import group_archive

FIELD='https://www.upstreamonline.com/field-development/woodside-ships-first-lng-cargo/2-1-2092906'
LNG='https://www.upstreamonline.com/lng/woodside-ships-first-lng-cargo/2-1-2092906'
TITLE='Woodside ships first LNG cargo from $12.5 billion Scarborough project'
CURATED={'rank':1,'reason':'First LNG shipment marks a major supply milestone.'}
PILOT={'rank':654,'reason':'Pilot rules: material development'}
def row(url,title=TITLE,source='Upstream',day='2026-12-23',timestamp='',selection=None):
    r=[day,title,url,source,timestamp,'Oil & Gas']
    return r+[selection] if selection else r

class ArticleIdentityTests(unittest.TestCase):
    def test_same_upstream_article_retains_editorial_metadata(self):
        r,a=consolidate([row(FIELD,selection=CURATED),row(LNG,timestamp='2026-12-23T03:25:05+00:00',selection=PILOT)],baseline_urls={FIELD})
        self.assertEqual(len(r),1);self.assertEqual(r[0][2],FIELD)
        self.assertEqual(r[0][4],'2026-12-23T03:25:05+00:00')
        self.assertEqual(r[0][6],CURATED);self.assertEqual(a,{LNG:FIELD})
    def test_alias_survives_next_refresh_and_rediscovery(self):
        r,a=consolidate([row(FIELD),row(LNG)],{LNG:FIELD},existing_urls={FIELD})
        self.assertEqual(a,{LNG:FIELD})
        r,a=consolidate(r,a,existing_urls={FIELD})
        self.assertEqual(len(r),1);self.assertEqual(a,{LNG:FIELD})
    def test_different_publishers_and_distinct_article_ids_not_collapsed(self):
        examples=[row(FIELD),row(FIELD.replace('2092906','2092907')),
                  row(FIELD.replace('upstreamonline.com','hydrogeninsight.com'),source='Hydrogen Insight'),
                  row('https://example.com/news/a',source='Example'),
                  row('https://example.com/news/b',source='Example')]
        r,a=consolidate(examples)
        self.assertEqual(len(r),5);self.assertEqual(a,{})
    def test_known_publisher_ids(self):
        pairs=[
            ('https://economictimes.indiatimes.com/industry/energy/articleshow/123456789.cms','https://economictimes.indiatimes.com/industry/renewables/articleshow/123456789.cms?utm_source=x'),
            ('https://www.ft.com/content/92d091a1-c303-4506-a122-774a6aeb3b4c','https://ft.com/content/92d091a1-c303-4506-a122-774a6aeb3b4c?shareType=nongift'),
            ('https://www.rigzone.com/news/article-14-dec-2026-185302-article/','https://rigzone.com/news/renamed-14-dec-2026-185302-article/'),
            ('https://renewablesnow.com/news/example-1306907/','https://www.renewablesnow.com/news/renamed-1306907/'),
            ('https://www.reuters.com/business/energy/example-2026-12-16/','https://www.reuters.com/business/sustainable-business/example-2026-12-16/')]
        for a,b in pairs:
            self.assertIsNotNone(publisher_id(a));self.assertEqual(publisher_id(a),publisher_id(b))
    def test_exxonmirrors_and_regulatory_repeats(self):
        a='https://corporate.exxonmobil.com/news/news-releases/2026/1217-exxonmobil-reaches-final-investment-decision-on-papua-lng'
        b='https://investor.exxonmobil.com/company-information/press-releases/detail/1219/exxonmobil-reaches-final-investment-decision-on-papua-lng'
        title='ExxonMobil reaches final investment decision on Papua LNG'
        r,aliases=consolidate([row(a,title,'ExxonMobil','2026-12-17'),row(b,title,'ExxonMobil','2026-12-17')],baseline_urls={a})
        self.assertEqual(len(r),1);self.assertEqual(aliases,{b:a})
        r,_=consolidate([row(a,title,'ExxonMobil','2026-12-17'),row(b,title,'ExxonMobil','2026-12-18')])
        self.assertEqual(len(r),2)
    def test_curated_groups_remap_alias_without_self_group(self):
        other='https://example.com/news/woodside'
        rows=[row(FIELD),row(other,source='Example')]
        self.assertEqual(group_archive(rows[:1],{'articleAliases':{LNG:FIELD}},{'baseline':[[LNG,FIELD]]}),[])
        self.assertEqual(group_archive(rows,{'articleAliases':{LNG:FIELD}},{'baseline':[[LNG,other]]}),[[FIELD,other]])
    @unittest.skipUnless(shutil.which('node'),'Node required for actual dashboard JavaScript test')
    def test_frontend_migrates_legacy_shortlist_and_import(self):
        template=(Path(__file__).resolve().parents[1]/'dashboard/template.html').read_text()
        funcs=template[template.index('function rawArticleURL('):template.index('function matchesHost(')]
        funcs+=template[template.index('function addArticle('):template.index('// Load the new edition')]
        starter=[row(FIELD,selection=CURATED)]
        pre='const starter='+json.dumps(starter)+'; const editionCoverage='+json.dumps({'articleAliases':{LNG:FIELD},'retiredArchiveUrls':[]})+';'
        pre+='const saved=new Set(['+json.dumps(LNG)+']),savedSnapshots=new Map(),articles=new Map();'
        pre+='''
const assert=require("node:assert/strict");
const validDate=d=>/^\\d{4}-\\d{2}-\\d{2}$/.test(d);
const parsePublicationTime=t=>t?Date.parse(t):null;
const categoryNames=new Set(["Oil & Gas"]);
const resolveSource=s=>s,publisherFor=s=>({name:s}),peersForArticle=()=>[],inferCategory=()=>"Oil & Gas";
'''
        tail='''
starter.forEach(row=>addArticle(row));
assert.equal(saved.size,1); assert.ok(saved.has(starter[0][2]));
const alias=Object.keys(editionCoverage.articleAliases)[0];
const old=starter[0].slice(); old[2]=alias;
loadShortlist({version:2,groups:[{anchor:alias,articles:[old]}]});
assert.equal(saved.size,1);assert.equal(articles.size,1);
assert.equal(importerURL(alias).href,starter[0][2]);
const newURL=starter[0][2].replace("field-development","energy-transition");
const imported=old.slice(); imported[2]=newURL;
assert.equal(addArticle(imported),"duplicate");assert.equal(articles.size,1);
assert.deepEqual(articles.get(starter[0][2]).aiSelection,starter[0][6]);
'''
        result=subprocess.run(['node','-e',pre+funcs+tail],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
