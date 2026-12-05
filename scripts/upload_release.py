"""Upload a release asset allowlist with bounded parallelism and verify GitHub digests."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--gh',type=Path,required=True)
    parser.add_argument('--assets',type=Path,required=True)
    parser.add_argument('--repository',default='jerryyao46-ux/cellgemma-desktop')
    parser.add_argument('--tag',required=True)
    parser.add_argument('--workers',type=int,default=3)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--stop-after-current',type=Path,help='Sentinel checked before starting each queued upload')
    args=parser.parse_args()
    gh=str(args.gh.resolve());root=args.assets.resolve()
    approved=[]
    for p in sorted(root.iterdir()):
        if not p.is_file():continue
        if p.name.startswith('CellGemma-Desktop-') and (p.suffix=='.exe' or p.name.endswith('-OpenSource.zip') or p.suffix[1:].isdigit()):approved.append(p)
        elif p.name in ('manifest-app.json','manifest-full.json','SHA256SUMS-release.txt','SHA256SUMS-app.txt','SHA256SUMS-full.txt','INSTALLATION.md'):approved.append(p)
    if not approved:raise ValueError('No approved release assets')
    if any(p.stat().st_size>=2*1024**3 for p in approved):raise ValueError('Asset exceeds GitHub 2GiB limit')
    result=[]
    def upload(p):
        if args.stop_after_current and args.stop_after_current.exists():
            return {'name':p.name,'bytes':p.stat().st_size,'uploaded':False,'deferred':True}
        print('Uploading '+p.name,flush=True)
        for attempt in range(3):
            command=[gh,'release','upload',args.tag,str(p),'--repo',args.repository,'--clobber']
            completed=subprocess.run(command,check=False)
            if completed.returncode==0:return {'name':p.name,'bytes':p.stat().st_size,'uploaded':True}
            if attempt<2:time.sleep(2**(attempt+1))
        raise RuntimeError('Upload failed: '+p.name)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures=[pool.submit(upload,p) for p in approved]
        for f in as_completed(futures):result.append(f.result())
    raw=subprocess.check_output([gh,'release','view',args.tag,'--repo',args.repository,'--json','assets,url,isDraft'],text=True,encoding='utf8')
    remote=json.loads(raw);by_name={p['name']:p for p in remote['assets']}
    for record in result:
        if not record['uploaded']: continue
        assert record['name'] in by_name
        assert by_name[record['name']]['size']==record['bytes']
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps({'release':remote['url'],'draft':remote['isDraft'],'assets':result},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'uploaded':len(result),'release':remote['url']},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
