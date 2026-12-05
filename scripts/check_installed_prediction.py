"""Short-budget real-weight smoke through an installed EXE, never a mock model."""
import argparse,json,os,subprocess,time,urllib.request,math
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--package',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
app=a.package.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False);connection=out/'connection.json'
env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONHOME=r'C:\invalid-python',PYTHONPATH=r'C:\invalid-python')
env['PATH']=str(Path(os.environ['WINDIR'])/'System32')+';'+os.environ['WINDIR']
proc=subprocess.Popen([str(app/'CellGemma Desktop.exe'),'--headless','--port-file',str(connection)],cwd=out,env=env)
try:
 deadline=time.monotonic()+45
 while not connection.exists():
  if proc.poll() is not None:raise RuntimeError('Desktop startup failed')
  if time.monotonic()>deadline:raise TimeoutError('Desktop startup timeout')
  time.sleep(.2)
 c=json.loads(connection.read_text(encoding='utf8'))
 def api(route,body=None):
  request=urllib.request.Request(c['base_url']+route,data=None if body is None else json.dumps(body).encode(),headers={'X-Session-Token':c['token'],'Content-Type':'application/json'})
  return json.load(urllib.request.urlopen(request,timeout=30))
 spec={'dataset':'k562','control_index':0,'perturbation':{'kind':'genetic','genes':['MYC']},'max_new_tokens':128,'temperature':.7,'seed':42,'device':'cuda'}
 ident=api('/api/predict',spec)['job_id'];deadline=time.monotonic()+300
 while True:
  job=api('/api/jobs/'+ident)
  if job['status']=='completed':break
  if job['status'] in ('failed','cancelled'):raise RuntimeError(str(job))
  if time.monotonic()>deadline:raise TimeoutError('Prediction timeout')
  time.sleep(1)
 result=api('/api/results/'+job['result_id']);assert len(result['rows'])==18238
 assert result['metadata']['model_revision']=='6212145e0131d3744171739ea5232afc6aaa7c76'
 assert result['metrics']['generated_tokens']<=128
 for row in result['rows']:
  assert math.isfinite(row['predicted']) and row['predicted']>=0
 report={'passed':True,'kind':'128-token real-model installation connectivity smoke, not biological accuracy evaluation','package':str(app),'metrics':result['metrics'],'metadata':result['metadata']}
 (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
 api('/api/model/unload',{})
finally:
 if proc.poll() is None:proc.terminate();proc.wait(timeout=15)
