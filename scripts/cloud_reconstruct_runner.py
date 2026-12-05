"""Reconstruct exact Full release assets on an ephemeral GitHub runner."""
from __future__ import annotations
import argparse, hashlib, json, os
from pathlib import Path
import re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor


def main():
 p=argparse.ArgumentParser();p.add_argument('--directory',type=Path,required=True);p.add_argument('--repository',required=True);p.add_argument('--version',required=True);a=p.parse_args()
 assert re.fullmatch(r'\d+\.\d+\.\d+',a.version)
 assert a.repository=='jerryyao46-ux/cellgemma-desktop'
 root=a.directory.resolve();tag='v'+a.version
 recipe=root/'full-reconstruction-recipe.json'
 data=json.loads(recipe.read_text(encoding='utf8'))
 # The reviewed recipe's patch filename stays patch.bin even when Release uses a descriptive asset label.
 patch=root/'full-reconstruction-patch.bin'; local_patch=root/'patch.bin'
 if not local_patch.exists():os.link(patch,local_patch)
 parts=sorted(root.glob(f'CellGemma-Desktop-v{a.version}-Windows-x64-App.zip.[0-9][0-9][0-9]'))
 assert len(parts)==3
 app=root/data['sources']['app']['name'];digest=hashlib.sha256()
 with app.open('xb') as f:
  for part in parts:
   with part.open('rb') as src:
    for block in iter(lambda:src.read(8*1024**2),b''):f.write(block);digest.update(block)
 assert app.stat().st_size==data['sources']['app']['size'] and digest.hexdigest()==data['sources']['app']['sha256']
 # These exact downloaded input copies are no longer needed; never remove repository or user files.
 for part in parts:
  assert part.resolve().is_relative_to(root) and part.name.startswith(f'CellGemma-Desktop-v{a.version}-Windows-x64-App.zip.')
  part.unlink()
 out=root/'full-parts'
 subprocess.run([sys.executable,str(Path(__file__).with_name('reconstruct_release.py')),'restore','--recipe',str(recipe),'--app',str(app),'--download-models','--temp-dir',str(root/'model-temp'),'--parts-output',str(out),'--part-bytes','1900000000','--expect-recipe-sha256','eb40b0ca98d494cc82037f6ba2ff24084745c1e119394aef6f7557d357c3574d','--expect-full-sha256','8beed598581d7c3ca328909bb7e84ca6b3d213e556579420ac19ee0eebae36e5','--report',str(root/'reconstruction-report.json')],check=True)
 manifest=json.loads((root/'manifest-full.json').read_text(encoding='utf8'))
 remote=json.loads(subprocess.check_output(['gh','release','view',tag,'--repo',a.repository,'--json','assets'],text=True))
 existing={x['name']:x for x in remote['assets']}
 def upload(item):
  path=out/item['name'];assert path.stat().st_size==item['bytes']
  h=hashlib.sha256()
  with path.open('rb') as f:
   for b in iter(lambda:f.read(8*1024**2),b''):h.update(b)
  assert h.hexdigest()==item['sha256']
  current=json.loads(subprocess.check_output(['gh','release','view',tag,'--repo',a.repository,'--json','assets'],text=True))
  old=next((x for x in current['assets'] if x['name']==item['name']),None)
  if old:
   if old['size']==item['bytes'] and old.get('digest')=='sha256:'+item['sha256']:
    print('Verified existing asset:',item['name'],flush=True);return
   raise RuntimeError('Existing release asset differs; preserve it for review: '+item['name'])
  subprocess.run(['gh','release','upload',tag,str(path),'--repo',a.repository],check=True)
  print('Uploaded exact asset:',item['name'],flush=True)
 with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(upload,manifest['parts']))
 print('All exact Full release parts are uploaded and match the original installer manifest.',flush=True)

if __name__=='__main__':main()
