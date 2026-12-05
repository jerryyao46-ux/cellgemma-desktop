"""Validate default on-disk model discovery through the real native launcher."""
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

root=Path(__file__).resolve().parents[1]
app=root/'release'/'CellGemma Desktop'
out=root/'qa'/('final-startup-'+uuid.uuid4().hex[:8])
out.mkdir(parents=True)
port=out/'connection.json'
shot=out/'desktop.png'
command=[str(app/'CellGemma Desktop.exe'),'--port-file',str(port),'--screenshot',str(shot),'--exit-after','15']
env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONPATH=r'C:\invalid-global-python')
process=subprocess.Popen(command,cwd=str(root),env=env)
try:
    deadline=time.monotonic()+30
    while not port.exists():
        if process.poll() is not None:raise RuntimeError('Desktop exited before startup')
        if time.monotonic()>deadline:raise TimeoutError('Desktop startup timed out')
        time.sleep(.2)
    config=json.loads(port.read_text(encoding='utf8'))
    def get(route):
        req=urllib.request.Request(config['base_url']+route,headers={'X-Session-Token':config['token']})
        return json.load(urllib.request.urlopen(req,timeout=30))
    status=get('/api/status')
    assert status['model']['downloaded'] is True
    assert Path(status['model']['path']).resolve()==(app/'models'/'google-cellgemma-e4b').resolve()
    assert not status['model']['loaded']
    catalog=get('/api/catalog')
    assert len(catalog['datasets'])==13
    assert sum(x['cell_count'] for x in catalog['datasets'])==200
    assert len(get('/api/history')['runs'])==2
    process.wait(timeout=35)
    assert process.returncode==0
    assert shot.stat().st_size>10000
    report={'passed':True,'native_exit_code':process.returncode,'default_bundled_model':status['model'],'environment':status['environment'],'dataset_count':13,'published_controls':200,'real_example_history':2,'screenshot':str(shot)}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
finally:
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=15)
