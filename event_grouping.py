"""Deterministic, conservative cross-publisher event matching.

Uses headline evidence, not article-body embeddings. Reviewed editorial groups and
explicit follow-ups take precedence. Recomputed for every archive on every run.
"""
from __future__ import annotations
import datetime as dt
import itertools
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

ROOT = Path(__file__).resolve().parent
VERSION = 2
WINDOW = 6  # seven inclusive calendar days
STOP = set("a an the and or of to in on for from with by at as is was were are be been its their it this that after before over amid despite about more new latest major global company group news update updates announces announced says said report reports source sources plans plan sets seeks year years million billion energy power project projects renewable renewables capacity around worth up down into out off has have had will also".split())
GENERIC = set("wind solar offshore onshore gas oil lng hydrogen storage battery electricity grid connection land auction tender agreement deal stake share production plant facility field development investment construction operation output supply contract licensing licence license approvals permit energy mw gw sign mou memorandum agreement transfer complete award secure strike further progress development expansion scheme fund program programme facility plant operations decision fid terms".split())
PEERS = set("shell bp equinor totalenergies exxonmobil chevron eni iberdrola rwe orsted akerbp".split())
# Equivalences represent a common event from opposite sides or alternate wording.
ALIASES = {
    "exxon mobil": "exxonmobil", "exxon": "exxonmobil", "total energies": "totalenergies",
    "aker bp": "akerbp", "papua new guinea": "papua", "png": "papua",
    "greek": "greece", "italian": "italy", "norwegian": "norway",
    "british": "britain", "united kingdom": "britain", "uk": "britain",
    "german": "germany", "french": "france", "chilean": "chile",
    "south korean": "korea", "south korea": "korea",
    "flng": "floating lng", "first cargo": "first shipment",
    "final investment decision": "fid", "greenlights": "fid", "greenlight": "fid",
    "greenlit": "fid", "green lights": "fid",
    "megawatts": "mw", "megawatt": "mw", "gigawatts": "gw", "gigawatt": "gw",
    "megawatt hours": "mwh", "gigawatt hours": "gwh", "megawatt hour": "mwh", "gigawatt hour": "gwh",
    "shareholding": "stake", "shareholdings": "stake",
    "buyout": "transfer", "acquisition": "transfer", "acquires": "transfer", "acquired": "transfer",
    "acquire": "transfer", "acquiring": "transfer", "buys": "transfer", "buy": "transfer", "bought": "transfer",
    "sells": "transfer", "sell": "transfer", "sold": "transfer", "sale": "transfer",
    "divestment": "transfer", "divest": "transfer", "divests": "transfer",
    "disposal": "transfer", "disposes": "transfer",
    "wins": "award", "won": "award", "awarded": "award", "awards": "award",
    "successful": "award", "bags": "award",
    "signed": "sign", "signs": "sign", "signing": "sign",
    "completes": "complete", "completed": "complete", "completion": "complete",
    "secures": "secure", "secured": "secure", "securing": "secure",
    "strikes": "strike", "struck": "strike",
    "turbines": "turbine", "farms": "farm", "plants": "plant",
    "contracts": "contract", "licenses": "license", "licences": "license", "permits": "permit",
    "factories": "plant", "factory": "plant", "facilities": "plant", "facility": "plant", "buses": "bus", "reactors": "reactor"
}
_ALIAS_RE = re.compile(r'\b(?:' + '|'.join(re.escape(x) for x in sorted(ALIASES,key=len,reverse=True)) + r')\b')
GENERIC_HEADLINE = re.compile(r'^(?:intimation under regulation|notice of|interim order|media release|temporary it disruption|press release|update on commissioning|production figures|market data)\b',re.I)
STAGES = {
    'transfer': r'\btransfer\b',
    'award': r'\baward\b.*\b(?:auction|contract|order|tender|licen[cs]e|permit|grant)\b|\b(?:auction|contract|tender)\b.*\baward\b',
    'tender': r'\b(?:invites? bids|launch(?:es|ed)? (?:a |the )?tender|seeks? bids|request for proposals|opens? (?:.* )?tender)\b',
    'fid': r'\bfid\b',
    'finance': r'\b(?:financial close|closes? financing|financing agreement|secure financing)\b',
    'construct': r'\b(?:starts? construction|begins? construction|breaks? ground|construction commences|construction begins)\b',
    'install': r'\b(?:all turbines? installed|complete turbine installation|installation complete)\b',
    'operate': r'\b(?:first (?:power|electricity|oil|gas|shipment|lng cargo)|commences? production|starts? production|commercial operations|commission(?:s|ed|ing))\b',
    'halt': r'\b(?:suspend\w*|halt\w*|paus\w*|shut(?:s|ting)? down)\b',
    'resume': r'\b(?:resum\w*|restart\w*|reopen\w*)\b',
    'agreement': r'\b(?:sign|agreement|offtake|supply contract)\b',
    'amend': r'\b(?:rewrit\w*|amend\w*|renegotiat\w*)\b.*\bcontract\b',
    'module_departure': r'\b(?:leaves?|depart\w*)\b.*\b(?:fabrication|yard|hall)\b',
    'module_nearing': r'\b(?:near\w*|approach\w*)\b.*\b(?:completion|complete)\b',
    'delay': r'\b(?:delays?|delayed|postpon\w*)\b',
}
STAGE_RE = {k:re.compile(v) for k,v in STAGES.items()}
STRONG_STAGES = {'award','tender','fid','finance','construct','install','operate','halt','resume','amend','module_departure','module_nearing'}
TECH = set('wind solar lng oil gas nuclear hydrogen battery ammonia carbon geothermal hydro'.split())

def canonical_url(u):
    p=urlsplit(u)
    q=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith('utm_')])
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or '/',q,''))

def normalize(text):
    text=unicodedata.normalize('NFKD',text.casefold()).replace('ø','o')
    text=''.join(c for c in text if not unicodedata.combining(c))
    text=re.sub(r"['’]s\b", '', text)
    text=re.sub(r'(?<=\d)(?=mw\b|gw\b|mwh\b|gwh\b|mtpa\b|bpd\b)', ' ', text)
    text=re.sub(r'[-–—/]',' ',text)
    digits={'one':'1','two':'2','three':'3','four':'4','five':'5','six':'6','seven':'7','eight':'8','nine':'9','ten':'10','eleven':'11','twelve':'12','thirteen':'13','fourteen':'14','fifteen':'15'}
    text=re.sub(r'\b('+'|'.join(digits)+r')(?= (?:global )?(?:plants?|factories|facilities|buses|reactors)\b)',lambda m:digits[m.group()],text)
    return _ALIAS_RE.sub(lambda m:ALIASES[m.group()],text)

@dataclass(frozen=True)
class Signature:
    row: list
    day: int
    title: str
    words: frozenset
    pairs: frozenset
    stages: frozenset
    quantities: dict
    money: dict
    generic: bool
    status: str
    technologies: frozenset

def signature(r):
    title=normalize(r[1]); title=re.sub(r'\b(\d+)\s+(?:out of|of)\s+(?:its\s+)?\d+\s+(?:global\s+)?plant\b',r'\1 plant',title); tokens=re.findall(r'[^\W_]+',title)
    words=frozenset(w for w in tokens if (len(w)>=3 or w in PEERS) and w not in STOP and not w.isdigit())
    pairs=frozenset(zip(tokens,tokens[1:]))
    quantities=defaultdict(set)
    for num,unit in re.findall(r'\b(\d[\d,]*(?:\.\d+)?)\s*(mw|gw|mwh|gwh|mtpa|bpd|bcfd|%|percent)\b',title):
        value=float(num.replace(',',''))
        unit, factor={'gw':('mw',1000),'gwh':('mwh',1000),'percent':('%',1)}.get(unit,(unit,1))
        quantities[unit].add(value*factor)
    # Distinguish counts of operating sites and discrete equipment; a later
    # restart of 13 sites cannot be collapsed into an earlier 10-site restart.
    for number,unit in re.findall(r'\b(\d[\d,]*)\s+(?:out of |of (?:its )?)?(?:\d+\s+)?(?:global |electric |coal )?(plant|bus|reactor)\b',title):
        quantities[unit].add(float(number.replace(',','')))
    money=defaultdict(set)
    for currency,number,scale in re.findall(r'(?<!\w)(usd|us\$|\$|eur|€|gbp|£|inr|rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(billion|bn|million|mn|crore|cr|lakh|m|b)?',title):
        cur={'us$':'usd','$':'usd','€':'eur','£':'gbp','rs':'inr','rs.':'inr','₹':'inr'}.get(currency,currency)
        mult={'billion':1e9,'bn':1e9,'b':1e9,'million':1e6,'mn':1e6,'m':1e6,'crore':1e7,'cr':1e7,'lakh':1e5}.get(scale,1)
        money[cur].add(float(number.replace(',',''))*mult)
    stages=frozenset(k for k,p in STAGE_RE.items() if p.search(title))
    status='complete' if re.search(r'\b(?:complete|closes? (?:the )?(?:transfer|transaction)|finalises?|finalizes?)\b',title) else 'proposed' if re.search(r'\b(?:plans? to|proposes?|considers?|in talks|mulls?|eyes|weighs?|edges closer|may|could|as early as|to resume|to deploy|nearing completion)\b',title) else ''
    return Signature(r,dt.date.fromisoformat(r[0]).toordinal(), ' '.join(tokens), words,pairs,stages,dict(quantities),dict(money),bool(GENERIC_HEADLINE.search(r[1])),status,words&TECH)

def quantity_match(a,b,unit):
    return any(abs(x-y)<=max(0.001,max(x,y)*0.015) for x in a.quantities[unit] for y in b.quantities[unit])

def conflict(a,b):
    if abs(a.day-b.day)>WINDOW or a.generic or b.generic:return True
    if {a.status,b.status}=={'complete','proposed'}:return True
    if ('delay' in a.stages and 'progress' in b.words) or ('delay' in b.stages and 'progress' in a.words):return True
    if ('resume' in a.stages&b.stages) and (a.status=='proposed')!=(b.status=='proposed'):return True
    if ('plant' in a.quantities and 'as early as' in b.title) or ('plant' in b.quantities and 'as early as' in a.title):return True
    if a.status=='proposed' and b.stages & {'fid','operate','construct','award'} and b.status!='proposed':return True
    if b.status=='proposed' and a.stages & {'fid','operate','construct','award'} and a.status!='proposed':return True
    sa,sb=a.stages&STRONG_STAGES,b.stages&STRONG_STAGES
    if sa and sb and not sa&sb:return True
    if 'transfer' in a.stages and sb-{'award'} and 'transfer' not in b.stages:return True
    if 'transfer' in b.stages and sa-{'award'} and 'transfer' not in a.stages:return True
    if any(not quantity_match(a,b,u) for u in a.quantities.keys()&b.quantities.keys()):return True
    return False

def score(a,b,freq,pair_freq,n):
    if conflict(a,b): return 0
    if a.title==b.title and len(a.words)>=3: return 10
    # Individual grants under one programme are different events when the
    # named recipients are different, even if the programme has a rare name.
    if 'award' in a.words&b.words and ('fund' in a.words&b.words or 'grant' in a.words&b.words):
        pa,pb=normalize(a.row[3]),normalize(b.row[3])
        if 'fund' in a.words&b.words:
            # Remove a shared programme name ending in "fund"; the recipient
            # must also match, not merely the grant scheme.
            aw,bw=a.title.split(),b.title.split()
            program=set()
            for i,w in enumerate(aw):
                for j,v in enumerate(bw):
                    if w!=v:continue
                    k=0
                    while i+k<len(aw) and j+k<len(bw) and aw[i+k]==bw[j+k]:k+=1
                    seq=aw[i:i+k]
                    if len(seq)>=3 and 'fund' in seq:program.update(seq)
            remaining=(a.words&b.words)-program-GENERIC-STOP-{'grant','nuclear','round','first'}
            if program and not remaining:return 0
        if pa!=pb and len(pa)>4 and len(pb)>4 and pa in a.title and pb in b.title and pa not in b.title and pb not in a.title:return 0
    # MoUs with the same government but different counterparties are not
    # the same agreement; the first named party is a conservative veto.
    if 'mou' in a.words&b.words:
        x,y=a.title.split()[0],b.title.split()[0]
        if x!=y and x not in b.words and y not in a.words:return 0
    shared=a.words&b.words
    if len(shared)<3:return 0
    # Location/project terms and low-frequency names outrank boilerplate.
    distinctive={w for w in shared if w not in GENERIC and w not in PEERS and freq[w]<=max(18,n*.025)}
    phrases={p for p in a.pairs&b.pairs if pair_freq[p]<=max(12,n*.012) and
             any(w in distinctive for w in p) and not any(w in {'a','the','of','in','to','and','on','for','with'} for w in p)}
    qty=any(quantity_match(a,b,u) for u in a.quantities.keys()&b.quantities.keys())
    money_match=any(abs(x-y)<=max(x,y)*.015 for u in a.money.keys()&b.money.keys() for x in a.money[u] for y in b.money[u])
    co=bool(shared&PEERS)
    action=bool(a.stages&b.stages)
    weight=lambda w:math.log((n+1)/(freq[w]+1))+1
    intersection=sum(weight(w) for w in shared)
    aw=sum(weight(w) for w in a.words); bw=sum(weight(w) for w in b.words)
    coverage=intersection/max(min(aw,bw),1)
    jaccard=intersection/max(aw+bw-intersection,1)
    # A rare name pair plus transaction/milestone, or a peer + location +
    # matching capacity/technology, can bridge differently worded headlines.
    same_pub=a.row[3].casefold()==b.row[3].casefold()
    if same_pub:
        if len(shared)<4 or coverage<.88 or jaccard<.67 or len(distinctive)<2:return 0
    else:
        compact=(len(distinctive)>=2 and coverage>=.61 and jaccard>=.38 and len(shared)>=4)
        anchored=(bool(phrases) and (action or qty or money_match or len(shared)>=5) and coverage>=.46 and jaccard>=.23)
        measured=(co and qty and bool(distinctive) and len(shared)>=3 and (bool(a.technologies&b.technologies) or action) and coverage>=.40)
        named_event=(co and action and any(x in distinctive and y in distinctive for x,y in phrases) and coverage>=.36 and jaccard>=.18)
        if not(compact or anchored or measured or named_event):return 0
        if not action and not qty and not money_match and not phrases and jaccard<.54:return 0
    return 1.0+coverage+jaccard+min(len(phrases),2)*.22+(.32 if qty else 0)+(.20 if money_match else 0)+(.22 if action else 0)

def group_archive(rows, edition, rules):
    """Return disjoint groups of URLs, preserving reviewed exceptions and story updates."""
    signatures=[signature(r) for r in rows]
    aliases={canonical_url(x):canonical_url(y) for x,y in edition.get('articleAliases',{}).items()}
    def mapped(url):
        url=canonical_url(url)
        return aliases.get(url,url)
    by_url={mapped(s.row[2]):i for i,s in enumerate(signatures)}
    explicit=set()
    def add_separate(x,y):
        i,j=by_url.get(mapped(x)),by_url.get(mapped(y))
        if i is not None and j is not None and i!=j:explicit.add(frozenset((i,j)))
    for a,b in rules.get('separate',[]):add_separate(a,b)
    earlier={}
    for record in [*rules.get('updates',[]),*edition.get('storyUpdates',[])]:
        if len(record)>=2:
            a,b=map(mapped,record[:2]);
            if a!=b:earlier[a]=b
    for a in earlier:
        visited=set();b=earlier[a]
        while b!=a and b not in visited:
            visited.add(b);add_separate(a,b)
            if b not in earlier:break
            b=earlier[b]
    groups={i:{i} for i in range(len(rows))};owner=list(range(len(rows)))
    def prohibited(a,b):return frozenset((a,b)) in explicit
    def merge(i,j):
        u,v=owner[i],owner[j]
        if u==v:return True
        a,b=groups[u],groups[v]
        if any(prohibited(x,y) for x in a for y in b):return False
        if (len(a),-u)<(len(b),-v):u,v,a,b=v,u,b,a
        a.update(b)
        for x in b:owner[x]=u
        del groups[v];return True
    # Editorial-reviewed links first; only split to honor explicit separate pairs
    # or follow-up chains, not a noisy headline heuristic.
    for group in [*rules.get('same',[]),*rules.get('baseline',[])]:
        members=sorted({by_url[mapped(u)] for u in group if mapped(u) in by_url})
        partitions=[]
        for i in members:
            if not any(merge(j,i) for j in partitions):partitions.append(i)
    reviewed_members={i for g in groups.values() if len(g)>1 for i in g}
    freq=Counter(w for s in signatures for w in s.words)
    pf=Counter(p for s in signatures for p in s.pairs)
    inverted=defaultdict(list)
    for i,s in enumerate(signatures):
        for w in s.words:inverted[w].append(i)
    matches={};edges=[]
    for i,a in enumerate(signatures):
        candidate=Counter(j for w in a.words for j in inverted[w] if j>i and abs(a.day-signatures[j].day)<=WINDOW)
        for j,count in candidate.items():
            if count<3 or prohibited(i,j):continue
            sc=score(a,signatures[j],freq,pf,len(rows))
            if sc:matches[i,j]=sc;edges.append((sc,i,j))
    def pairscore(i,j):return matches.get(tuple(sorted((i,j))),0)
    for sc,i,j in sorted(edges,key=lambda x:(-x[0],x[1],x[2])):
        a,b=groups[owner[i]],groups[owner[j]]
        if a is b:continue
        # Complete-link avoids transitive mistakes. A singleton can join a reviewed
        # group through an exact alternate URL/title or multiple strong corroborations,
        # provided no explicit follow-up/separate-event or milestone contradiction.
        if all(pairscore(x,y)>0 for x in a for y in b):
            merge(i,j);continue
        if min(len(a),len(b))!=1:continue
        small,big=(a,b) if len(a)==1 else (b,a);x=next(iter(small))
        support=[y for y in big if pairscore(x,y)>=2.0]
        # Exact headline match can attach a publisher variant even when a trusted
        # cluster contains a differently framed headline with different total value.
        exact=any(pairscore(x,y)==10 for y in big)
        if exact or (big <= reviewed_members and len(support)>=2 and len({rows[y][3] for y in support})>=2 and len(support)*2>=len(big)):
            if all(not prohibited(x,y) for y in big) and all(abs(signatures[x].day-signatures[y].day)<=WINDOW for y in big):
                if exact or all(not conflict(signatures[x],signatures[y]) for y in big):
                    merge(i,j)
    result=[[rows[i][2] for i in sorted(g)] for g in groups.values() if len(g)>1]
    result.sort(key=lambda g:g[0])
    return result

def load_rules():
    return json.loads((ROOT/'data/editorial_groups.json').read_text(encoding='utf-8'))
