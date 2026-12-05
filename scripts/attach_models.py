"""Attach already-verified model assets to the portable folder, without caches."""
import json
import os
from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
source = (root/'models'/'google-cellgemma-e4b').resolve()
app = (root/'release'/'CellGemma Desktop').resolve()
target = (app/'models'/'google-cellgemma-e4b').resolve()
if not target.is_relative_to(app): raise ValueError('Invalid model destination')
manifest = json.loads((source/'manifest.json').read_text(encoding='utf8'))
target.mkdir(parents=True,exist_ok=True)
for item in manifest['files']:
    src=(source/item['path']).resolve()
    dst=(target/item['path']).resolve()
    if not src.is_relative_to(source) or not dst.is_relative_to(target): raise ValueError('Invalid asset path')
    if not src.is_file() or src.stat().st_size != item['size']: raise ValueError('Source asset is incomplete: '+str(src))
    dst.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists():
        if os.path.samefile(src,dst): continue
        if dst.stat().st_size != item['size']: raise ValueError('Destination asset differs; preserve it for inspection: '+str(dst))
        # A matching size is insufficient proof. Do not overwrite an existing model.
        import hashlib
        algorithm=item['algorithm']
        h=hashlib.sha256() if algorithm=='sha256' else hashlib.sha1()
        if algorithm=='git-blob-sha1':h.update(f'blob {item["size"]}\0'.encode())
        with dst.open('rb') as f:
            for b in iter(lambda:f.read(8*1024**2),b''):h.update(b)
        if h.hexdigest()!=item['digest']:raise ValueError('Destination asset checksum differs: '+str(dst))
        continue
    try:os.link(src,dst)
    except OSError:shutil.copy2(src,dst)
shutil.copy2(source/'manifest.json',target/'manifest.json')
metadata_path=app/'dependency-manifest.json'
metadata=json.loads(metadata_path.read_text(encoding='utf8'))
metadata.update(model_included=True,model_id=manifest['model_id'],model_revision=manifest['revision'],model_bytes=manifest['total_bytes'])
metadata_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf8')
readme=app/'PORTABLE-README.txt'
text=readme.read_text(encoding='utf8')
text=text.replace('此基础发行包不含模型权重。','此完整发行目录已包含全部模型权重，首次启动无需重新下载。')
readme.write_text(text,encoding='utf8')
print(json.dumps({'files':len(manifest['files']),'model_bytes':manifest['total_bytes'],'revision':manifest['revision'],'target':str(target)},ensure_ascii=False,indent=2))
