"""Deduplicate the same publisher article before grouping different coverage.

Only confirmed publisher URL patterns are used for ID-based equivalence. Unknown
publishers keep URL identity; identical headlines alone are not sufficient.
"""
from __future__ import annotations
import re
import unicodedata
from collections import defaultdict
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

VERSION=1
UUID=r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'

def normalized_url(url):
    p=urlsplit(url)
    q=urlencode(sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
                       if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid'}))
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or '/','',q))

def publisher_id(url):
    p=urlsplit(url);host=(p.hostname or '').lower().removeprefix('www.');path=p.path.rstrip('/')
    patterns={
        'upstreamonline.com':r'/(2-1-\d+)$',
        'hydrogeninsight.com':r'/(2-1-\d+)$',
        'ft.com':r'/content/('+UUID+r')$',
        'energyintel.com':r'/('+UUID+r')$',
        'economictimes.indiatimes.com':r'/articleshow/(\d+)\.cms$',
        'rigzone.com':r'-(\d+)-article$',
        'renewablesnow.com':r'/news/[^/]+-(\d{6,})$',
    }
    if host in patterns:
        match=re.search(patterns[host],path,re.I)
        if match:return ('id',host,match.group(1).lower())
    # Reuters and Bloomberg article slugs include the publication day; the
    # section path can vary. Deliberately exclude wire-service syndications.
    if host=='reuters.com':
        match=re.search(r'/([^/]+-\d{4}-\d{2}-\d{2})$',path,re.I)
        if match:return ('id',host,match.group(1).lower())
    if host=='bloomberg.com':
        match=re.search(r'/news/articles/(\d{4}-\d{2}-\d{2}/[^/]+)$',path,re.I)
        if match:return ('id',host,match.group(1).lower())
    return None

def clean_title(title):
    return ' '.join(re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',title).casefold()))

def identity(row):
    url=row[2];pid=publisher_id(url)
    if pid:return pid
    p=urlsplit(url);host=(p.hostname or '').lower().removeprefix('www.');path=p.path.rstrip('/')
    # Official press release mirrored on ExxonMobil's corporate and investor
    # sites. Same date, substantive normalized title and slug must all match.
    slug=None
    if host=='investor.exxonmobil.com':
        m=re.fullmatch(r'/company-information/press-releases/detail/\d+/([^/]+)',path)
        if m:slug=m.group(1)
    elif host=='corporate.exxonmobil.com':
        m=re.fullmatch(r'/news/news-releases/\d{4}/\d{4}-([^/]+)',path)
        if m:slug=m.group(1)
    if slug and len(slug)>30 and row[3].casefold()=='exxonmobil':
        return ('official-release','exxonmobil',row[0],slug.casefold(),clean_title(row[1]))
    # reNEWS can move one dated, substantive story between section paths.
    if host=='renews.biz' and len(path.rsplit('/',1)[-1])>=25 and not p.query:
        return ('section-slug',host,row[0],path.rsplit('/',1)[-1].casefold(),clean_title(row[1]))
    return ('url',normalized_url(url))

def resolve_alias(url,aliases):
    seen=set()
    while url in aliases and url not in seen:
        seen.add(url);url=aliases[url]
    return url

def selection(row):
    v=row[6] if len(row)>6 and isinstance(row[6],dict) else None
    if v and isinstance(v.get('rank'),int):
        return v
    return None

def consolidate(rows,previous_aliases=None,baseline_urls=(),existing_urls=()):
    old=dict(previous_aliases or {});baseline=set(baseline_urls);existing=set(existing_urls)
    prior_targets=set(old.values());active={r[2]:r for r in rows}
    buckets=defaultdict(list)
    for r in rows:
        target=resolve_alias(r[2],old)
        key=identity(active[target]) if target in active else identity(r)
        buckets[key].append(r)
    result=[];aliases={}
    for members in buckets.values():
        # Keep the existing canonical address whenever possible, especially
        # imported editorial baseline links and earlier alias targets.
        best=min(members,key=lambda r:(r[2] not in prior_targets,r[2] not in baseline,r[2] not in existing,not bool(selection(r)),not bool(r[4]),r[2]))
        retained=list(best)
        timed=next((r for r in members if r[0]==retained[0] and r[4]),None)
        if not retained[4] and timed:retained[4]=timed[4]
        choices=[x for r in members if (x:=selection(r))]
        if choices:
            chosen=min(choices,key=lambda x:(x.get('reason','').startswith('Pilot rules:'),x['rank']))
            if len(retained)<7:retained.append(chosen)
            else:retained[6]=chosen
        if any(len(r)>7 and r[7] is True for r in members):
            while len(retained)<8:retained.append(None)
            retained[7]=True
        result.append(retained)
        for r in members:
            if r[2]!=retained[2]:aliases[r[2]]=retained[2]
    active_urls={r[2] for r in result}
    combined={**old,**aliases}
    # Flatten aliases to a live canonical URL. Never resurrect an old article
    # that has been removed for scope/eligibility reasons.
    final={}
    for raw in sorted(combined):
        target=resolve_alias(raw,combined)
        if raw!=target and raw not in active_urls and target in active_urls:final[raw]=target
    return result,final
