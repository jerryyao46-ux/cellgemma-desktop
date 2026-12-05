"""Split verified ZIP64 releases below GitHub's per-asset 2 GiB limit.
The installer consumes the exact embedded manifest and verifies all SHA256 values.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
import zipfile

PART_BYTES = 1_900_000_000


def split_archive(archive: Path, output: Path, version: str, flavor: str, part_bytes=PART_BYTES, repository='jerryyao46-ux/cellgemma-desktop'):
    archive=archive.resolve(); output=output.resolve()
    if part_bytes <= 0 or part_bytes >= 2*1024**3: raise ValueError('Each part must be smaller than 2 GiB')
    if flavor not in ('app','full'): raise ValueError('Invalid flavor')
    if archive.name != f'CellGemma-Desktop-v{version}-Windows-x64-{flavor.title()}.zip': raise ValueError('Unexpected archive name')
    output.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        if any(not n.startswith('CellGemma Desktop/') or '..' in Path(n).parts for n in names):raise ValueError('Invalid canonical archive root')
        if 'CellGemma Desktop/CellGemma Desktop.exe' not in names:raise ValueError('Desktop executable missing')
        max_path=max(map(len,names))
        unpacked=sum(i.file_size for i in z.infolist())
    digest=hashlib.sha256(); parts=[]; total=0
    with archive.open('rb') as src:
        index=1
        while src.tell()<archive.stat().st_size:
            name=archive.name+f'.{index:03d}'
            destination=output/name
            if destination.exists():raise FileExistsError('Part already exists; preserve or choose another output folder: '+str(destination))
            count=0; part_hash=hashlib.sha256()
            with destination.open('xb') as dst:
                while count<part_bytes:
                    block=src.read(min(8*1024**2,part_bytes-count))
                    if not block:break
                    dst.write(block);count+=len(block);part_hash.update(block);digest.update(block)
            total+=count
            parts.append({'name':name,'bytes':count,'sha256':part_hash.hexdigest(),'url':f'https://github.com/{repository}/releases/download/v{version}/{quote(name)}'})
            print(f'{flavor}: {name} {count:,} bytes',flush=True);index+=1
    assert total==archive.stat().st_size
    manifest={'format':1,'version':version,'flavor':flavor,'repository':repository,'release_tag':'v'+version,
              'archive':{'name':archive.name,'bytes':total,'sha256':digest.hexdigest(),'root_directory':'CellGemma Desktop','executable':'CellGemma Desktop.exe'},
              'parts':parts,'required_free_bytes':55_000_000_000 if flavor=='full' else 12_000_000_000,
              'max_relative_path_chars':max_path,'unpacked_bytes':unpacked}
    target=output/f'manifest-{flavor}.json'
    target.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    checks='\n'.join(f'{p["sha256"]}  {p["name"]}' for p in parts)+'\n'+digest.hexdigest()+'  '+archive.name+'\n'
    (output/f'SHA256SUMS-{flavor}.txt').write_text(checks,encoding='utf-8')
    return manifest


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('archive',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--version',required=True)
    parser.add_argument('--flavor',choices=('app','full'),required=True)
    args=parser.parse_args()
    result=split_archive(args.archive,args.output,args.version,args.flavor)
    print(json.dumps({'parts':len(result['parts']),'bytes':result['archive']['bytes'],'sha256':result['archive']['sha256']},indent=2))

if __name__=='__main__':main()
