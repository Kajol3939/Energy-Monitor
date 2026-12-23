"""Build an independently editable, self-contained HTML edition from validated GitHub data."""
from __future__ import annotations
import argparse, hashlib, json, re
from pathlib import Path
import collector

ROOT = Path(__file__).resolve().parent

def js_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')

def render(template, snapshot, raw_sha):
    roster = json.loads((ROOT / 'sources.json').read_text(encoding='utf-8'))
    collector.validate(snapshot, [source['name'] for source in roster])
    edition = dict(snapshot['edition'])
    edition.update(backendManifestHash=raw_sha, backendCheckedAt=snapshot.get('run', {}).get('checkedAt'))
    result = template
    for key, value in [('starter', snapshot['articles']), ('editionCoverage', edition)]:
        pattern = r'^let ' + key + r' = .*;$'
        result, n = re.subn(pattern, lambda _: 'let ' + key + ' = ' + js_json(value) + ';', result, flags=re.M)
        if n != 1:
            raise ValueError(f'Expected exactly one {key} declaration; found {n}')
        decoded = json.loads(re.search(r'^let ' + key + r' = (.*);$', result, re.M).group(1))
        if decoded != value:
            raise ValueError(f'{key} read-back mismatch')
    def without_data(page):
        return re.sub(r'^let (?:starter|editionCoverage) = .*;$', '', page, flags=re.M)
    if without_data(result) != without_data(template):
        raise ValueError('Rendering modified unrelated frontend code')
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--snapshot', type=Path, default=ROOT/'data/snapshot.json')
    p.add_argument('--template', type=Path, default=ROOT/'dashboard/template.html')
    p.add_argument('--output', type=Path, default=ROOT/'dashboard/Energy_Monitor.html')
    p.add_argument('--script-check', type=Path)
    args = p.parse_args()
    raw=args.snapshot.read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    manifest=args.snapshot.parent/'mirror/manifest.json'
    if manifest.exists() and json.loads(manifest.read_text())['sha256']!=digest:
        raise ValueError('Snapshot checksum does not match published manifest')
    snapshot=json.loads(raw)
    page=render(args.template.read_text(encoding='utf-8'),snapshot,digest)
    if args.script_check:
        scripts=re.findall(r'<script>(.*?)</script>',page,re.S)
        if len(scripts)!=1: raise ValueError('Expected one inline dashboard script')
        args.script_check.write_text(scripts[0], encoding='utf-8')
    collector.atomic(args.output,page.encode('utf-8'))
    saved=args.output.read_text(encoding='utf-8')
    if saved!=page:raise ValueError('Rendered HTML read-back mismatch')
    print(f'Dashboard rendered: {len(snapshot["articles"])} articles; edition {snapshot["edition"]["updatedAt"]}; snapshot SHA256 {digest}')

if __name__=='__main__':main()
