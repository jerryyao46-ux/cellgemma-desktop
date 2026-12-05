"""End-to-end checks against the actual packaged app and official full model.
Run only after model download completes. No stub/mock model is used here.
"""
import argparse
import json
import math
from pathlib import Path
import time
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument('--connection', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
config = json.loads(args.connection.read_text(encoding='utf-8'))
args.output.mkdir(parents=True, exist_ok=True)

def request(route, body=None, as_bytes=False):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(config['base_url'] + route, data=data,
        headers={'X-Session-Token':config['token'], 'Content-Type':'application/json'})
    with urllib.request.urlopen(req, timeout=120) as res:
        raw = res.read()
        return raw if as_bytes else json.loads(raw)

def wait_job(ident, timeout=3600):
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        job = request('/api/jobs/' + ident)
        if job.get('stage') != previous:
            previous = job.get('stage')
            print(previous, flush=True)
        if job['status'] == 'completed': return job
        if job['status'] in ('failed','cancelled'): raise RuntimeError(json.dumps(job, ensure_ascii=False))
        time.sleep(2)
    raise TimeoutError('Real-model evaluation exceeded its time budget')

status = request('/api/status')
assert status['model']['downloaded'], 'complete, verified official model required'
loaded = wait_job(request('/api/model/load', {'device':'cuda'})['job_id'])
checks=[]
results=[]
for name, dataset, perturbation, expected in [
    ('panobinostat-tahoe','tahoe',{'kind':'chemical','name':'Panobinostat','smiles':'Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1','concentration':'0.5 uM'},19720),
    ('myc-k562','k562',{'kind':'genetic','genes':['MYC']},18238),
]:
    spec={'dataset':dataset,'control_index':0,'perturbation':perturbation,'max_new_tokens':8192,'temperature':0.7,'seed':42,'device':'cuda'}
    job=wait_job(request('/api/predict',spec)['job_id'])
    result=request('/api/results/'+job['result_id'])
    rows=result['rows']
    assert len(rows)==expected, (len(rows),expected)
    for row in rows:
        for key in ('control','mean_global','predicted','delta','residual'):
            assert math.isfinite(row[key]), (key,row)
        assert row['predicted']>=0
        assert abs(row['delta']-(row['predicted']-row['control'])) < 5e-6
        assert abs(row['residual']-(row['predicted']-row['mean_global'])) < 5e-6
        assert 'observed' not in row, 'no observed profile was supplied'
    assert result['metadata']['model_revision']=='6212145e0131d3744171739ea5232afc6aaa7c76'
    assert result['metrics']['ranked_up_count']+result['metrics']['ranked_down_count']>0
    raw_csv=request('/api/results/'+job['result_id']+'/csv',as_bytes=True)
    assert len(raw_csv.decode('utf-8-sig').strip().splitlines())==expected+1
    (args.output/(name+'.json')).write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    (args.output/(name+'.csv')).write_bytes(raw_csv)
    summary={'name':name,'id':job['result_id'],'metrics':result['metrics'],'metadata':result['metadata']}
    results.append(summary)
    checks.append(name+': official weights, complete gene rows, finite, nonnegative, algebra, export, provenance')
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
# Test cooperative cancellation after the model has been loaded and exercised.
job_id=request('/api/predict',{'dataset':'k562','control_index':0,'perturbation':{'kind':'genetic','genes':['MYC']},'max_new_tokens':8192,'temperature':0.7,'seed':43,'device':'cuda'})['job_id']
time.sleep(2)
request('/api/jobs/'+job_id+'/cancel',{})
for _ in range(90):
    state=request('/api/jobs/'+job_id)
    if state['status'] not in ('running','queued'): break
    time.sleep(1)
assert state['status']=='cancelled',state
assert not state.get('result_id'), 'cancelled partial output must not appear as a final result'
checks.append('cooperative cancellation leaves no fabricated final result')
report={'success':True,'checks':checks,'environment':status['environment'],'model':status['model'],'runs':results,'cancellation':state}
(args.output/'real-model-validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('REAL MODEL END-TO-END VALIDATION PASSED',flush=True)
