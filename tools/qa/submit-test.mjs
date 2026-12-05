import {chromium} from 'playwright';
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import assert from 'node:assert/strict';
const root=path.resolve(import.meta.dirname,'../..');
const app=path.join(root,'release','CellGemma Desktop');
const out=path.join(root,'qa','ui-submit-'+randomUUID().slice(0,8));
await fs.mkdir(out,{recursive:true});
const port=path.join(out,'connection.json');
const process=spawn(path.join(app,'CellGemma Desktop.exe'),['--headless','--port-file',port,'--data-root',path.join(out,'appdata'),'--model-dir',path.join(app,'models','google-cellgemma-e4b')],{stdio:'ignore',env:{...globalThis.process.env,HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1'}});
let browser;
try{
 let c;
 const deadline=Date.now()+30000;
 while(!c){
  try{c=JSON.parse(await fs.readFile(port,'utf8'));}catch(e){if(Date.now()>deadline)throw e;await new Promise(r=>setTimeout(r,200));}
 }
 browser=await chromium.launch({executablePath:'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.goto(c.base_url+'/#token='+c.token);
 await page.waitForFunction(()=>document.querySelector('#run-prediction').disabled===false);
 await page.locator('#dataset').selectOption('k562');
 await page.locator('#fill-example').click();
 await page.locator('.advanced-settings summary').click();
 await page.locator('#max-tokens').selectOption('128');
 await page.locator('#device').selectOption('cuda');
 await page.locator('#run-prediction').click();
 await page.waitForFunction(()=>!document.querySelector('#result-content').hidden,{},{timeout:180000});
 const metadata=JSON.parse(await page.locator('#raw-metadata').textContent());
 const hist=await page.evaluate(async token=>(await fetch('/api/history',{headers:{'X-Session-Token':token}})).json(),c.token);
 assert.equal(hist.runs.length,1);
 const result=await page.evaluate(async ({token,id})=>(await fetch('/api/results/'+id,{headers:{'X-Session-Token':token}})).json(),{token:c.token,id:hist.runs[0].id});
 assert.equal(result.rows.length,18238);
 assert.equal(result.metadata.parameters.max_new_tokens,128);
 assert.equal(result.metadata.dataset,'k562');
 assert.equal(result.metadata.truncated,true);
 assert.equal(result.metrics.generated_tokens,128);
 assert.match(await page.locator('#result-summary').innerText(),/18,238/);
 assert.equal(errors.length,0);
 const report={passed:true,method:'Real desktop EXE -> browser official MYC preset -> click run -> automatic GPU model load -> real 128-token prediction -> result',is_short_budget_connectivity_test:true,metrics:result.metrics,metadata:result.metadata,js_errors:errors};
 await fs.writeFile(path.join(out,'report.json'),JSON.stringify(report,null,2));
 await page.screenshot({path:path.join(out,'desktop-submit.png'),fullPage:true});
 console.log(JSON.stringify({passed:true,report:path.join(out,'report.json'),tokens:result.metrics.generated_tokens,genes:result.rows.length,seconds:result.metrics.elapsed_seconds},null,2));
 await page.evaluate(async token=>fetch('/api/model/unload',{method:'POST',headers:{'X-Session-Token':token,'Content-Type':'application/json'},body:'{}'}),c.token);
}finally{
 if(browser)await browser.close();
 process.kill();
 await new Promise(resolve=>{if(process.exitCode!==null)resolve();else process.once('exit',resolve);});
}
