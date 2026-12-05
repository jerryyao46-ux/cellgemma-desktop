"""Verify the installed App release on a clean Windows runner without dev Python."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--fixture',type=Path,required=True)
    args=parser.parse_args()
    app=args.package.resolve(); out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    port=out/'port.json'; shot=out/'desktop.png'
    if port.exists():raise FileExistsError('Use a fresh evidence directory')
    env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONHOME=r'C:\invalid-python',PYTHONPATH=r'C:\invalid-python')
    env['PATH']=str(Path(os.environ['WINDIR'])/'System32')+';'+os.environ['WINDIR']
    cmd=[str(app/'CellGemma Desktop.exe'),'--port-file',str(port),'--screenshot',str(shot),'--exit-after','30']
    process=subprocess.Popen(cmd,cwd=str(out),env=env)
    report={'package':str(app),'checks':{}}
    try:
        deadline=time.monotonic()+45
        while not port.exists():
            if process.poll() is not None:raise RuntimeError('Desktop exited before API startup')
            if time.monotonic()>deadline:raise TimeoutError('Desktop API startup timed out')
            time.sleep(.2)
        connection=json.loads(port.read_text(encoding='utf8'))
        def request(route,data=None,auth=True):
            headers={'Content-Type':'application/octet-stream'}
            if auth:headers['X-Session-Token']=connection['token']
            req=urllib.request.Request(connection['base_url']+route,data=data,headers=headers)
            with urllib.request.urlopen(req,timeout=20) as response:return json.load(response)
        status=request('/api/status')
        assert status['app_version']=='1.2.0'
        assert status['model']['downloaded'] is False
        assert Path(status['model']['path']).resolve()==(app/'models'/'google-cellgemma-e4b').resolve()
        assert len(request('/api/catalog')['datasets'])==13
        assert request('/api/history')['runs']==[]
        report['checks']['startup']=status
        try:request('/api/status',auth=False);raise AssertionError('Missing session token accepted')
        except urllib.error.HTTPError as exc:assert exc.code==403
        csv=request('/api/import?name=synthetic.csv&scale=log1p',b'gene,c1,c2\nTP53,1,3\nEGFR,2,4\nGAPDH,3,5\n')
        assert csv['genes_count']==3 and csv['cells_count']==2
        h5ad=request('/api/import?name=synthetic.h5ad&scale=log1p',args.fixture.read_bytes())
        assert h5ad['genes_count']==3 and h5ad['cells_count']==2
        report['checks']['csv']=csv;report['checks']['h5ad']=h5ad
        process.wait(timeout=45)
        assert process.returncode==0
        assert shot.is_file() and shot.stat().st_size>10000
        report.update(success=True,exit_code=process.returncode,screenshot=str(shot))
    except Exception:
        import traceback
        report.update(success=False,error=traceback.format_exc());raise
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=15)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
