"""Publisher-specific discovery policy; no paid credentials or article-body storage."""
from __future__ import annotations
import datetime as dt
import re
from urllib.parse import urlparse, parse_qs

CORE_NEWS = ('Reuters Energy','Reuters Sustainable Business','Bloomberg Energy','Renewables Now','Upstream','reNEWS','Norwegian Offshore Directorate')
# Article paths drawn from the publishers' own URLs and existing verified archive.
PATHS = {
    'Reuters Energy': r'^/(?:business/energy|world/[^/]+|business|markets/commodities)/[^/]+-20\d{2}-\d{2}-\d{2}$',
    'Reuters Sustainable Business': r'^/business/sustainable-business/[^/]+-20\d{2}-\d{2}-\d{2}$',
    'Bloomberg Energy': r'^/news/articles/20\d{2}-\d{2}-\d{2}/[^/]+$',
    'Upstream': r'^/[^/]+/[^/]+/2-1-\d+$',
    'Renewables Now': r'^/news/[^/]+-\d{5,}$',
    'Norwegian Offshore Directorate': r'^/en/whats-new/news/[^/]+/20\d{2}/[^/]+$',
    'TotalEnergies': r'^/(?:newsroom/(?!en$|fr$)[^/]{12,}|media/news/[^/]{12,})$',
    'BP': r'^/(?:[^/]+/)*press-and-publications/press-releases/[^/]+$|^/en/global/corporate/news-and-insights/press-releases/[^/]+$|^/bp-strategy-and-outlook-update-[^/]+$',
    'Shell': r'^/(?:news-and-insights/newsroom/news-and-media-releases/20\d{2}/|media/news-and-media-releases/20\d{2}/|shellenergy/[^/]+/news-and-insights/)[^/]+$',
    'Chevron': r'^/newsroom/20\d{2}/q[1-4]/[^/]+$|^/news-releases/news-release-details/[^/]+$',
    'ExxonMobil': r'^/news/news-releases/20\d{2}/[^/]+$|^/company-information/press-releases/detail/\d+/[^/]+$|^/locations/.+/newsroom/20\d{2}/[^/]+$',
    'Eni': r'^/en-it/media/(?:news|press-release)/20\d{2}/\d{2}/[^/]+$',
    'Iberdrola': r'^/press-room/news/detail/[^/]+$',
    'RWE': r'^/en/press/[^/]+/20\d{2}-\d{2}-\d{2}-[^/]+$|^/en/investor-relations/.+/news/news-20\d{2}-\d{2}-\d{2}[^/]*$',
    'Ørsted': r'^/en/media/news/20\d{2}/\d{2}/[^/]+$',
    'Aker BP': r'^/en/(?:news|borsmelding)/(?!(?:page|filter|release|category)$)[^/]+$|^/en/(?!news$|about$|contact$|careers$)[^/]{18,}$',
    'Equinor': r'^/news/20\d{6}-[^/]+$',
}
def is_priority(source):
    return source.get('peer',False) or source['name'] in CORE_NEWS

def article_path(url, source):
    u=urlparse(url); path=u.path.lower().rstrip('/')
    if source['name']=='reNEWS':
        if not path and re.fullmatch(r'\d+',parse_qs(u.query).get('p',[''])[0]):return True
        # WordPress article slugs; do not take sections, navigation, subscriptions or podcasts.
        return bool(re.search(r'/[^/]{12,}$',path) and '-' in path.split('/')[-1]
                    and not re.search(r'/(?:podcast[s]?|category|tag|author|page|about|subscribe|advertis\w*|feed|newsletter|privacy|contact|events?)(?:/|$)',path)
                    and not re.search(r'(?:podcast|daily-briefing|weekly-newsletter)$',path))
    pattern=PATHS.get(source['name'])
    return bool(re.search(pattern,path)) if pattern else True

# Visible publisher-local dates are accepted only where there is a single associated article.
MONTHS=r'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?'
VISIBLE=re.compile(
    rf'(?<![\d/])(?:20\d{{2}}-\d{{2}}-\d{{2}}|\d{{1,2}}[.\-/]\d{{1,2}}[.\-/]20\d{{2}}|\d{{1,2}}\s+(?:{MONTHS})\.?\s+20\d{{2}}|(?:{MONTHS})\.?\s+\d{{1,2}},?\s+20\d{{2}})(?!\d)',re.I)

def visible_dates(text,source):
    out=set()
    for m in VISIBLE.finditer(text):
        raw=m.group(); raw=re.sub(r'(?<=\w)\.(?=\s)','',raw).replace('Sept ','Sep ')
        formats=['%Y-%m-%d','%d.%m.%Y','%d-%m-%Y','%d/%m/%Y','%d %B %Y','%d %b %Y','%B %d, %Y','%b %d, %Y','%B %d %Y','%b %d %Y']
        # US publisher numeric slash notation is month-first, not European day-first.
        if source['name'] in {'Chevron','ExxonMobil'} and '/' in raw: formats=['%m/%d/%Y']
        for f in formats:
            try:out.add(dt.datetime.strptime(raw,f).date().isoformat());break
            except ValueError:pass
    if source['name'] in {'Chevron','ExxonMobil'}:
        for m in re.finditer(r'(?<![\d/])\d{1,2}/\d{1,2}/\d{2}(?![\d/])',text):
            try:
                date=dt.datetime.strptime(m.group(),'%m/%d/%y').date()
                if date.year>=2000:out.add(date.isoformat())
            except ValueError:pass
    return out

def permalink_date(url,source):
    # Use only publisher permalink forms that explicitly encode the article date.
    if not article_path(url,source):return ''
    if source['name'] in ('Reuters Energy','Reuters Sustainable Business','Bloomberg Energy'):
        m=re.search(r'(?:/|-)(20\d{2}-\d{2}-\d{2})(?:/|$)',urlparse(url).path)
        if m:
            try:return dt.date.fromisoformat(m[1]).isoformat()
            except ValueError:pass
    return ''

def candidate_order(url,source):
    path=urlparse(url).path
    stamp=permalink_date(url,source)
    m=re.search(r'(?<!\d)(20\d{2})-?(\d{2})-?(\d{2})(?!\d)',path)
    if not stamp and m:
        try:stamp=dt.date(int(m[1]),int(m[2]),int(m[3])).isoformat()
        except ValueError:pass
    return stamp

def allocate_search(sources,state,day,configured):
    """Conservative persisted request reservations; rotate across primary publishers and peers.
    Failed runs before publishing cannot persist a reservation; this isn't a provider-side cap.
    """
    state=dict(state or {})
    month=day.strftime('%Y-%m'); today=day.isoformat()
    monthly=state.get('monthCount',0) if state.get('month')==month else 0
    daily=state.get('dayCount',0) if state.get('day')==today else 0
    last=dict(state.get('lastSource',{})); slots=max(0,min(1,30-daily,930-monthly)) if configured else 0
    eligible=[s for s in sources if is_priority(s)]
    eligible.sort(key=lambda s:(last.get(s['name'],''),0 if s['name'] in CORE_NEWS else 1,s['name']))
    chosen={s['name'] for s in eligible[:slots]}
    for n in chosen:last[n]=dt.datetime.now(dt.timezone.utc).isoformat()
    return chosen,{'month':month,'monthCount':monthly+len(chosen),'day':today,'dayCount':daily+len(chosen),'lastSource':last}

def search_query(source):
    domain=urlparse(source['primary']).hostname.removeprefix('www.')
    if source['name']=='Reuters Energy': return 'site:reuters.com/business/energy (oil OR gas OR LNG OR power OR renewables OR upstream)'
    if source['name']=='Reuters Sustainable Business': return 'site:reuters.com/business/sustainable-business (energy OR wind OR solar OR nuclear OR carbon OR power)'
    if source.get('peer') or source['name']=='Norwegian Offshore Directorate':return 'site:'+domain+' '+source['name']
    return 'site:'+domain+' (oil OR gas OR LNG OR power OR wind OR solar OR renewables OR hydrogen OR grid)'
