"""Portable Energy Monitor pilot: bounded independent source retrieval + atomic file snapshot."""
from __future__ import annotations
import argparse, base64, concurrent.futures, csv, datetime as dt, gzip, hashlib, html, json, os, re, sys, tempfile, time
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse, parse_qsl, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo
from lxml import etree, html as lh
from event_grouping import group_archive, load_rules, VERSION as GROUPING_VERSION
from article_identity import consolidate, identity, resolve_alias, VERSION as IDENTITY_VERSION
try:
    from langdetect import detect, DetectorFactory
    DetectorFactory.seed = 0
except ImportError:
    detect = None

ROOT=Path(__file__).resolve().parent
IST=ZoneInfo('Asia/Kolkata')
USER_AGENT='EnergyMonitor/1.0 (public headline metadata reader)'
MAX_BYTES=2_500_000
PRIORITY=re.compile(r'\b(oil|gas|lng|flng|petroleum|exploration|drill\w*|offshore|upstream|pipeline|power|electric\w*|nuclear|reactor|renewab\w*|wind|solar|hydro\w*|grid|battery|storage|geotherm\w*|utility|utilities|energy|carbon|hydrogen|ammonia|biofuel\w*|ccs|ccus)\b',re.I)
MATERIAL=re.compile(r'\b(award\w*|discover\w*|approv\w*|permit\w*|invest\w*|acqui\w*|merg\w*|contract\w*|project\w*|capacity|launch\w*|commission\w*|start\w*|deal\w*|agreement\w*|licen[cs]\w*|auction\w*|tender\w*|regulat\w*|appoint\w*|strateg\w*|build\w*|expand\w*|finance\w*|financing|milestone|production)\b',re.I)
DOWNSTREAM=re.compile(r'\b(refin\w*|gasoline|petrol|retail fuel|service station|marketing margin)\b',re.I)
PRICE=re.compile(r'\b(prices? (?:rise|fall|slip|jump|dip|surge|drop|gain|edge|extend|climb|settle)|futures (?:rise|fall|slip|jump)|price forecast|market wrap|daily market)\b',re.I)
MARKET_SERIES=re.compile(r"\b(spot prices|spot cash|spark spreads?|natural gas futures|oil prices?,? (?:dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov)[a-z.]*|(?:gas and lng markets|renewable energy|gas needed to replace offline nuclear capacity),? (?:dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov)[a-z.]*|energy and equity market data|market evolution quarterly|price impacts|(?:weigh|impact|pressure|lift|boost) on (?:oil|gas|lng|power) prices|falling energy prices|market outlook|market forecast|price outlook|prices? to (?:fall|rise|increase|drop|decline|climb)|per barrel:.*profit revival|a barrel:.*profit revival)\b",re.I)
OUTLOOK=re.compile(r'\b(?:installations|demand|consumption|market|prices?) (?:may|could|will likely) (?:slow|rise|fall|grow|decline|increase|decrease)\b',re.I)
PEERS=re.compile(r'\b(totalenergies|bp|shell|chevron|exxonmobil|exxon mobil|eni|iberdrola|rwe|orsted|ørsted|aker bp|equinor)\b',re.I)
REGULATORY=re.compile(r'\b(uk|united kingdom|britain|norway|norwegian)\b',re.I)
ARTICLE_TYPES={'NewsArticle','Article','ReportageNewsArticle','PressRelease','BlogPosting'}

def now_iso(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
def canonical(value,base=''):
    try:
        u=urlparse(urljoin(base,str(value or '')))
        if u.scheme!='https' or not u.hostname or u.username or u.password: return None
        if u.hostname in {'localhost','127.0.0.1'} or not '.' in u.hostname: return None
        query=urlencode([(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid'}])
        return urlunparse(('https',u.netloc.lower(),u.path or '/','',query,''))
    except Exception: return None
def host(url): return (urlparse(url).hostname or '').removeprefix('www.')
def own(url,source):
    root=host(source['primary'])
    # Explicit official alternative hosts are permitted; indexes must still yield publisher URLs.
    domains={root,*[host(u) for u in source.get('alternatives',[])]}
    if source['name']=='BloombergNEF': domains.add('bnef.com')
    if source['name']=='ExxonMobil': domains.add('exxonmobil.com')
    return any(host(url)==d or host(url).endswith('.'+d) for d in domains if d)
def publication(raw):
    """Date-only means unknown time; never invent midnight or copy modified dates."""
    raw=str(raw or '').strip()
    if not raw: return None
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',raw): return (dt.date.fromisoformat(raw).isoformat(),'')
        try: d=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
        except ValueError: d=parsedate_to_datetime(raw)
        if not d: return None
        if not d.tzinfo: return (d.date().isoformat(),'')
        return (d.astimezone(IST).date().isoformat(),d.isoformat())
    except (ValueError,TypeError,OverflowError): return None
def clean(v): return re.sub(r'\s+',' ',html.unescape(str(v or ''))).strip()
def english(title,lang=''):
    if lang and not re.match(r'^en(?:[-_]|$)',lang,re.I): return False
    if detect:
        try: return detect(title)=='en' or bool(lang and re.match(r'^en(?:[-_]|$)',lang,re.I) and len(title.split())<7)
        except Exception: return False
    return bool(lang and re.match(r'^en(?:[-_]|$)',lang,re.I))
def eligible(title,source):
    peer=source.get('peer') or PEERS.search(title)
    if PRICE.search(title) or MARKET_SERIES.search(title): return False
    if title.endswith('?') and not peer: return False
    if OUTLOOK.search(title) and not peer and not re.search(r'\b(IEA|OPEC)\b',title,re.I): return False
    if not peer and DOWNSTREAM.search(title): return False
    return bool(peer or PRIORITY.search(title))
def category(title):
    if re.search(r'\b(lng|flng|oil|natural gas|gas field|gas-fired|upstream|drill\w*|petroleum|gas storage|pipeline)\b',title,re.I): return 'Oil & Gas'
    if re.search(r'\b(wind|solar|renewab\w*|hydropower|geothermal)\b',title,re.I): return 'Renewables'
    if re.search(r'\b(hydrogen|carbon capture|ccs|ccus|battery|ammonia|nuclear|biofuel\w*)\b',title,re.I): return 'Low Carbon'
    return 'Others'
def article_url(url,source):
    if not url or not own(url,source):return False
    path=urlparse(url).path.lower().rstrip('/')
    configured={urlparse(x).path.lower().rstrip('/') for x in [source['primary'],*source.get('alternatives',[])]}
    if not path or path in configured or re.search(r'/(?:topics?|tags?|category|categories|authors?|search|contact|about-us)(?:/|$)',path):return False
    if re.search(r'/(?:freeform)/',path):return False
    return True
def build_row(title,url,published,lang,source,start,end):
    title=clean(title);url=canonical(url)
    p=publication(published)
    if not article_url(url,source) or not p or not start<=p[0]<=end or len(title)<15 or len(title)>1000: return None
    if not english(title,lang) or not eligible(title,source): return None
    return [p[0],title,url,source['name'],p[1],category(title)]
def xml_text(el,names):
    for name in names:
        for x in el.xpath('./*[local-name()=$n]',n=name):
            v=clean(''.join(x.itertext()))
            if v:return v
    return ''
def parse_feed(body,url,source,start,end):
    try: tree=etree.fromstring(body,parser=etree.XMLParser(resolve_entities=False,no_network=True,recover=False))
    except (etree.XMLSyntaxError,ValueError): return None
    if etree.QName(tree).localname.lower() not in {'rss','feed','rdf'}: return None
    lang=tree.get('{http://www.w3.org/XML/1998/namespace}lang','') or xml_text(tree.find('channel') if tree.find('channel') is not None else tree,['language'])
    rows=[]; dated=[]
    for el in tree.xpath('//*[local-name()="item" or local-name()="entry"]'):
        title=xml_text(el,['title']); pub=xml_text(el,['pubDate','published','date'])
        p=publication(pub)
        if p: dated.append(p[0])
        links=el.xpath('./*[local-name()="link"]')
        target=next((x.get('href') or clean(''.join(x.itertext())) for x in links if x.get('rel','alternate')=='alternate'), '')
        row=build_row(title,canonical(target,url),pub,el.get('{http://www.w3.org/XML/1998/namespace}lang',lang),source,start,end)
        if row: rows.append(row)
    return rows,dated
def graph(obj):
    if isinstance(obj,list):
        for item in obj:yield from graph(item)
    elif isinstance(obj,dict):
        yield obj
        for key in ['@graph','itemListElement','item','mainEntity','hasPart']:
            if key in obj: yield from graph(obj[key])
def parse_html(body,url,source,start,end):
    try: doc=lh.fromstring(body)
    except (etree.ParserError,ValueError): return [],[],[],[]
    lang=doc.get('lang','') or ''
    rows=[];dated=[];feeds=[];candidates=[]
    for x in doc.xpath('//link[@href]'):
        if 'alternate' in (x.get('rel') or '').lower() and any(y in (x.get('type') or '').lower() for y in ('rss','atom')):
            u=canonical(x.get('href'),url)
            if u and own(u,source): feeds.append(u)
    for script in doc.xpath('//script[contains(@type,"ld+json")]'):
        try: data=json.loads(script.text or '')
        except (ValueError,TypeError):continue
        for o in graph(data):
            typ=o.get('@type',[]); types={typ} if isinstance(typ,str) else set(typ) if isinstance(typ,list) else set()
            if not types & ARTICLE_TYPES:continue
            title=o.get('headline') or o.get('name'); published=o.get('datePublished'); target=o.get('url') or o.get('mainEntityOfPage')
            if isinstance(target,dict):target=target.get('@id') or target.get('url')
            if not target: continue
            p=publication(published)
            if p: dated.append(p[0])
            row=build_row(title,canonical(target,url),published,o.get('inLanguage') or lang,source,start,end)
            if row:rows.append(row)
    def meta(*names):
        for name in names:
            val=doc.xpath('//meta[@property=$n or @name=$n or @itemprop=$n]/@content',n=name)
            if val:return val[0]
        return ''
    published=meta('article:published_time','datePublished','pubdate','publish-date','publication_date','parsely-pub-date')
    target=next(iter(doc.xpath('//link[@rel="canonical"]/@href')),url)
    p=publication(published)
    if p:dated.append(p[0])
    row=build_row(meta('og:title','twitter:title','headline') or clean(' '.join(doc.xpath('//h1//text()'))),canonical(target,url),published,lang,source,start,end)
    if row:rows.append(row)
    # Article links in dated lists: only associated <time datetime> is used.
    for block in doc.xpath('//article|//li[.//time[@datetime]]'):
        stamp=next(iter(block.xpath('.//time[@datetime]/@datetime')), '')
        if not stamp:continue
        p=publication(stamp)
        if p:dated.append(p[0])
        links=block.xpath('.//h1//a[@href]|.//h2//a[@href]|.//h3//a[@href]|.//h4//a[@href]') or block.xpath('.//a[@href]')
        for a in links[:3]:
            target=canonical(a.get('href'),url);title=clean(' '.join(a.itertext()))
            row=build_row(title,target,stamp,lang,source,start,end)
            if row:rows.append(row);break
    # Potential recent article links: actually open article metadata, never date from crawl.
    for a in doc.xpath('//article//a[@href]|//h2//a[@href]|//h3//a[@href]'):
        u=canonical(a.get('href'),url);title=clean(' '.join(a.itertext()))
        if article_url(u,source) and len(title)>20 and eligible(title,source) and u!=url and u not in candidates:
            candidates.append(u)
    for a in doc.xpath('//a[@href]'):
        u=canonical(a.get('href'),url);title=clean(' '.join(a.itertext()))
        if article_url(u,source) and u not in candidates and len(title)>25 and eligible(title,source) and re.search(r'(?:/news/|/media/|/press(?:-|/)|/articleshow/|/article/|/news-releases/|/2-1-)',urlparse(u).path,re.I):
            candidates.append(u)
    return rows,dated,list(dict.fromkeys(feeds)),candidates
def fetch(url,timeout=10,headers=None):
    req=Request(url,headers={'User-Agent':USER_AGENT,'Accept':'application/rss+xml,application/atom+xml,text/html,application/json,*/*',**(headers or {})})
    with urlopen(req,timeout=timeout) as r:
        body=r.read(MAX_BYTES+1)
        if len(body)>MAX_BYTES:raise ValueError('response exceeded size cap')
        return body,r.geturl()
def search_fallback(source,start,end,api_key,known):
    if not api_key: return [],['Indexed news API not configured (BRAVE_SEARCH_API_KEY); fallback remains outstanding.']
    out=[];notes=[]
    # One bounded query per source and cycle, plus direct article publication metadata validation.
    query='site:'+host(source['primary'])+' energy oil gas LNG power renewables'
    if source.get('peer'):query='site:'+host(source['primary'])+' '+source['name']
    try:
        params=urlencode({'q':query,'freshness':start+'to'+end,'search_lang':'en','count':20})
        body,_=fetch('https://api.search.brave.com/res/v1/news/search?'+params,headers={'X-Subscription-Token':api_key,'Accept':'application/json'})
        results=json.loads(body).get('results',[])
        notes.append(f'Indexed news search: {len(results)} returned; up to 5 new URLs checked. Index page age is not a verified publication date.')
        attempts=0
        for r in results[:20]:
            u=canonical(r.get('url'))
            if not u or not own(u,source) or u in known: continue
            if attempts>=5:break
            attempts+=1
            known.add(u)
            try:
                b,actual=fetch(u,timeout=8);rr,_,_,_=parse_html(b,actual,source,start,end)
                out.extend(rr)
            except Exception as e:
                # Reuters/Bloomberg use date-bearing article-level permalinks. Accept exact publisher search metadata
                # only when the specific path contains an unambiguous ISO date.
                match=re.search(r'(?:/|-)(20\d{2}-\d{2}-\d{2})(?:/|$)',urlparse(u).path)
                if source['name'] in {'Reuters Energy','Reuters Sustainable Business','Bloomberg Energy'} and match:
                    row=build_row(r.get('title'),u,match.group(1),'en',source,start,end)
                    if row:out.append(row);notes.append('Headline/link-only: '+u);continue
                notes.append('Article metadata unverified: '+u+' ('+type(e).__name__+')')
        return out,notes
    except Exception as e:return [],['Indexed news search failed: '+safe_error(e)]
def safe_error(e):
    if isinstance(e,HTTPError):return 'HTTP '+str(e.code)
    if isinstance(e,URLError):return 'network error: '+str(e.reason)[:120]
    return type(e).__name__+': '+str(e)[:120]
def source_run(source,start,end,existing,api_key):
    rows=[];dates=[];notes=[];seen=set();candidates=[];routes=[source['primary'],*source.get('alternatives',[])]
    deadline=time.monotonic()+65
    while routes and len(seen)<5 and time.monotonic()<deadline:
        url=routes.pop(0)
        if url in seen:continue
        seen.add(url)
        try:
            body,actual=fetch(url)
            if not own(actual,source): raise ValueError('redirect outside configured publisher')
            parsed=parse_feed(body,actual,source,start,end)
            if parsed is not None:
                found,d=parsed;rows+=found;dates+=d;notes.append(f'Feed {url}: {len(found)} eligible; dated inventory {min(d) if d else "none"}–{max(d) if d else "none"}.')
            else:
                found,d,feeds,links=parse_html(body,actual,source,start,end)
                rows+=found;dates+=d;routes+=feeds;candidates+=links
                notes.append(f'Listing {url}: {len(found)} eligible dated records; {len(links)} candidate links; {len(feeds)} discovered feed routes.')
        except Exception as e:notes.append(f'{url}: {safe_error(e)}')
    known=set(existing)|{r[2] for r in rows};checked=0
    for u in dict.fromkeys(candidates):
        if checked>=5 or time.monotonic()>=deadline: break
        if u in known:continue
        known.add(u);checked+=1
        try:
            b,actual=fetch(u,timeout=8); rr,dd,_,_=parse_html(b,actual,source,start,end); rows+=rr;dates+=dd
            notes.append(f'Metadata {u}: {len(rr)} eligible.')
        except Exception as e:notes.append(f'Metadata {u}: {safe_error(e)}')
    if time.monotonic()<deadline:
        found,n=search_fallback(source,start,end,api_key,known);rows+=found;notes+=n
    else:notes.append('Indexed fallback not executed: source time budget exhausted.')
    unique={r[2]:r for r in rows}
    # Partial generic extraction is not proof of a complete publisher inventory.
    usable=bool(unique) or any(start<=d<=end for d in dates)
    status='Limited' if usable or dates else 'Unavailable'
    notes.append('Pilot: full channel, pagination and historical gap reconciliation not certified; source checkpoint not advanced.')
    return source['name'],list(unique.values()),status,notes,usable
def load_snapshot(path):
    if path.exists():return json.loads(path.read_text(encoding='utf-8'))
    with gzip.open(ROOT/'data/seed.json.gz','rt',encoding='utf-8') as f:return json.load(f)
def validate(snapshot,source_names):
    if snapshot.get('schemaVersion')!=1 or not isinstance(snapshot.get('articles'),list) or not isinstance(snapshot.get('edition'),dict):raise ValueError('invalid snapshot schema')
    seen=set()
    for r in snapshot['articles']:
        if not isinstance(r,list) or len(r)<6 or not publication(r[0]) or not r[1] or not canonical(r[2]) or not r[3]:raise ValueError('invalid article row')
        if r[2] in seen:raise ValueError('duplicate exact URL '+r[2])
        seen.add(r[2])
    e=snapshot['edition']
    if not publication(e['start']) or not publication(e['end']) or not publication(e['updatedAt']):raise ValueError('invalid dates')
    if set(x[0] for x in e['sources'])!=set(source_names) or len(e['sources'])!=len(source_names):raise ValueError('source roster mismatch')
    for x in e['sources']:
        if x[1] not in {'Checked','Limited','Unavailable'} or len(x)!=5:raise ValueError('invalid source status')
    if e.get('groupingVersion')==GROUPING_VERSION:
        grouped=set()
        for group in e.get('coverageGroups',[]):
            if not isinstance(group,list) or len(group)<2 or len(group)!=len(set(group)):
                raise ValueError('invalid event group')
            if any(u not in seen or u in grouped for u in group):
                raise ValueError('overlapping or unknown event member')
            grouped.update(group)
    if e.get('articleIdentityVersion')==IDENTITY_VERSION:
        keys=[identity(r) for r in snapshot['articles']]
        if len(keys)!=len(set(keys)):raise ValueError('duplicate publisher article identity')
        aliases=e.get('articleAliases',{})
        if not isinstance(aliases,dict) or any(not canonical(u) or u in seen or v not in seen for u,v in aliases.items()):
            raise ValueError('invalid article alias mapping')
def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.tmp-')
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def write_csv(path,headers,rows):
    import io
    buf=io.StringIO(newline='');w=csv.writer(buf);w.writerow(headers);w.writerows(rows);atomic(path,buf.getvalue().encode('utf-8-sig'))
def preserve_retry(old,start,end,stamp):
    mark='RETRY_STATE='
    previous=old.rsplit(mark,1)[-1] if mark in old else ''
    try: state,_=json.JSONDecoder().raw_decode(previous)
    except (ValueError,TypeError):state={'lastSuccessfulDiscoveryAt':None,'pending':[],'nextAction':''}
    pending=state.get('pending',[])
    if not isinstance(pending,list):pending=[]
    existing=next((x for x in pending if x.get('route')=='pilot full-inventory reconciliation'),None)
    if existing:
        existing['from']=min(existing.get('from',start),start);existing['to']=max(existing.get('to',end),end);existing['attempts']=int(existing.get('attempts',0))+1;existing['lastAttemptAt']=stamp
    else:pending.append({'from':start,'to':end,'route':'pilot full-inventory reconciliation','cause':'execution_backlog','attempts':1,'lastAttemptAt':stamp})
    state['pending']=pending;state['nextAction']='Review individual source routes, missing intervals and configured indexed search.'
    return mark+json.dumps(state,ensure_ascii=False,separators=(',',':'))
def merge(snapshot,results,sources,stamp,start,end):
    # Audit only pilot additions, preserving the imported historical baseline.
    with gzip.open(ROOT/'data/seed.json.gz','rt',encoding='utf-8') as f:
        baseline_urls={r[2] for r in json.load(f)['articles']}
    source_by_name={s['name']:s for s in sources}
    articles={}
    retired=[]
    for r in snapshot['articles']:
        source=source_by_name.get(r[3])
        if r[2] not in baseline_urls and source and (not eligible(r[1],source) or not article_url(r[2],source)):
            retired.append(r[2]);continue
        articles[r[2]]=r
    canonical_seen={canonical(r[2]) for r in articles.values()}
    old=snapshot['edition'];old_status={x[0]:x for x in old['sources']}
    added=0;fresh=False;next_rank=max((r[6].get('rank',0) for r in articles.values() if len(r)>6 and isinstance(r[6],dict)),default=0)+1
    coverage=[];resultmap={x[0]:x for x in results}
    for source in sources:
        name=source['name']
        if name not in resultmap:continue
        _,rows,status,notes,usable=resultmap[name];fresh|=usable
        for r in rows:
            url=canonical(r[2])
            if not url or url in canonical_seen:continue
            if source.get('peer') or PEERS.search(r[1]) or (PRIORITY.search(r[1]) and MATERIAL.search(r[1])):
                r=r+[{'rank':next_rank,'reason':'Pilot rules: peer or potentially material energy development; editorial verification pending.'}];next_rank+=1
            articles[r[2]]=r;canonical_seen.add(url);added+=1
    distinct,alias_map=consolidate(list(articles.values()),old.get('articleAliases',{}),baseline_urls,{r[2] for r in snapshot['articles']})
    suppressed=len(articles)-len(distinct)
    existing_urls={r[2] for r in snapshot['articles']}
    added=sum(r[2] not in existing_urls for r in distinct)
    all_rows=sorted(distinct,key=lambda r:(r[0],r[4] or '',r[2]),reverse=True)
    if fresh:
        e={**old,'updatedAt':stamp,'start':start,'end':end,'additionalHeadlines':sum(start<=r[0]<=end and r[3] not in old_status for r in all_rows)}
    else:
        e=dict(old)
    for source in sources:
        name=source['name'];base=old_status[name]
        if name in resultmap:
            _,rows,status,notes,_=resultmap[name]
            prior=base[4];retry=preserve_retry(prior,start,end,stamp)
            note=f'Actual pilot check {stamp}; requested {start}–{end}. '+ ' | '.join(notes)+'\n'+retry
        else:
            status=base[1];note=base[4]
        coverage.append([name,status,str(sum(e['start']<=r[0]<=e['end'] and r[3]==name for r in all_rows)),source['primary'],note])
    e['sources']=coverage
    if retired:e['retiredArchiveUrls']=list(dict.fromkeys([*e.get('retiredArchiveUrls',[]),*retired]))
    e['articleAliases']=alias_map
    e['articleIdentityVersion']=IDENTITY_VERSION
    # Rewrite update endpoints to the active article; never display a story
    # update pointing back to an alias of itself.
    active={r[2] for r in all_rows}
    updates=[];seen_updates=set()
    for update in e.get('storyUpdates',[]):
        if len(update)<3:continue
        a,b=resolve_alias(update[0],alias_map),resolve_alias(update[1],alias_map)
        if a in active and b in active and a!=b and (a,b) not in seen_updates:
            updates.append([a,b,*update[2:]]);seen_updates.add((a,b))
    e['storyUpdates']=updates
    e['coverageGroups']=group_archive(all_rows,e,load_rules())
    e['groupingVersion']=GROUPING_VERSION
    e['groupedAt']=stamp
    return {'schemaVersion':1,'articles':all_rows,'edition':e,'provenance':snapshot.get('provenance',{}),'run':{'checkedAt':stamp,'requestedStart':start,'requestedEnd':end,'attempted':len(results),'added':added,'removedIneligiblePilotRows':len(retired),'duplicateArticleRowsConsolidated':suppressed,'freshEvidence':fresh,'status':'PILOT — LIMITED COVERAGE' if fresh else 'PILOT — NO VERIFIED FRESH EVIDENCE','sourceChecks':{n:{'status':st,'verifiedCandidates':len(rows),'routes':notes} for n,rows,st,notes,u in results}}}
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--mode',choices=['all','priority'],default='all');ap.add_argument('--output',type=Path,default=ROOT/'data');ap.add_argument('--seed-only',action='store_true'); args=ap.parse_args()
    sources=json.loads((ROOT/'sources.json').read_text(encoding='utf-8'));names=[s['name'] for s in sources]
    snapshot=load_snapshot(args.output/'snapshot.json');validate(snapshot,names)
    day=dt.datetime.now(IST).date();start=(day-dt.timedelta(days=6)).isoformat();end=day.isoformat();stamp=now_iso()
    if not args.seed_only:
        selected=[s for s in sources if args.mode=='all' or s['priority']]
        existing={r[2] for r in snapshot['articles']} | set(snapshot['edition'].get('articleAliases',{}))
        api_key=os.environ.get('BRAVE_SEARCH_API_KEY','')
        results=[]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            jobs={pool.submit(source_run,s,start,end,existing,api_key):s for s in selected}
            for future in concurrent.futures.as_completed(jobs):
                s=jobs[future]
                try: r=future.result()
                except Exception as e:r=(s['name'],[],'Unavailable',['Collector exception: '+safe_error(e)],False)
                results.append(r);print(s['name'],r[2],len(r[1]),flush=True)
        snapshot=merge(snapshot,results,sources,stamp,start,end)
    validate(snapshot,names)
    e=snapshot['edition']; data=json.dumps(snapshot,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    # Publish a single coherent JSON snapshot; CSVs are derived from that snapshot.
    write_csv(args.output/'headlines.csv',['Date','Headline','Source Link','Source','Published At'],[r[:5] for r in snapshot['articles']])
    write_csv(args.output/'coverage.csv',['Checked date (IST)','Window start (IST)','Window end (IST)','Source','Access status','Headlines in edition','Checked URL','Access notes'],[[end,e['start'],e['end'],*r] for r in e['sources']])
    atomic(args.output/'snapshot.json',data)
    if json.loads((args.output/'snapshot.json').read_text(encoding='utf-8'))!=snapshot:raise RuntimeError('read-back mismatch')
    packed=base64.b64encode(gzip.compress(data,mtime=0)).decode('ascii')
    mirror=args.output/'mirror';mirror.mkdir(parents=True,exist_ok=True)
    parts=[]
    for i in range(0,len(packed),60000):
        name=f'part-{i//60000:03d}.b64';atomic(mirror/name,packed[i:i+60000].encode('ascii'));parts.append(name)
    for path in mirror.glob('part-*.b64'):
        if path.name not in parts:path.unlink()
    manifest={'schemaVersion':1,'sha256':hashlib.sha256(data).hexdigest(),'encoding':'gzip+base64','parts':parts,'editionUpdatedAt':e['updatedAt'],'checkedAt':snapshot.get('run',{}).get('checkedAt'),'articleCount':len(snapshot['articles'])}
    atomic(mirror/'manifest.json',json.dumps(manifest,indent=2).encode('utf-8'))
    if hashlib.sha256(gzip.decompress(base64.b64decode(''.join((mirror/x).read_text() for x in parts)))).hexdigest()!=manifest['sha256']:raise RuntimeError('mirror checksum mismatch')
    print(json.dumps({'rows':len(snapshot['articles']),'edition':e['updatedAt'],'run':{k:v for k,v in snapshot.get('run',{}).items() if k!='sourceChecks'}},ensure_ascii=False))
if __name__=='__main__': main()
