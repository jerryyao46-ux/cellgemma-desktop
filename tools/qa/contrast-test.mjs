import {chromium} from 'playwright';
import fs from 'node:fs/promises';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'../..');
const data=JSON.parse(await fs.readFile(path.join(root,'qa/visual-v1.1/connection.json'),'utf8'));
const browser=await chromium.launch({executablePath:'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
await page.goto(data.base_url+'/#token='+data.token);
await page.waitForFunction(()=>document.querySelector('#connection-status').textContent.includes('已连接'));
const report=[];
for(const theme of ['light','dark']){
 await page.evaluate(theme=>document.documentElement.dataset.theme=theme,theme);
 await page.waitForTimeout(200);
 const result=await page.evaluate(()=>{
  const rgba=s=>{const m=s.match(/[\d.]+/g);return m?[+m[0],+m[1],+m[2],m[3]===undefined?1:+m[3]]:[0,0,0,0];};
  const blend=(fg,bg)=>[0,1,2].map(i=>fg[i]*fg[3]+bg[i]*(1-fg[3])).concat([1]);
  const luminance=c=>c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
  const results=[];
  for(const selector of ['.page-heading h1','.page-heading p','.step-heading h2','label','.field-help','.control-help','.context-tab.active','#run-prediction','.nav-item.active','.nav-caption','.sidebar-research p','.result-empty h3','.result-empty p']){
   const e=document.querySelector(selector);if(!e||e.getBoundingClientRect().width===0)continue;
   const cs=getComputedStyle(e);const fg=rgba(cs.color);let chain=[];for(let node=e;node;node=node.parentElement)chain.push(node);let bg=[255,255,255,1];
   for(const node of chain.reverse()){const st=getComputedStyle(node);let c=rgba(st.backgroundColor);if(c[3]===0&&st.backgroundImage.includes('gradient')){const stops=st.backgroundImage.match(/rgba?\([^)]+\)/g);if(stops?.length)c=rgba(stops[stops.length-1]);}bg=blend(c,bg);}
   const f=blend(fg,bg);const a=luminance(f),b=luminance(bg);const ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
   results.push({selector,ratio:Number(ratio.toFixed(2)),font:cs.fontSize,color:cs.color,background:bg.slice(0,3)});
  }return results;
 });
 report.push({theme,textContrast:result});
}
console.log(JSON.stringify(report,null,2));
await fs.writeFile(path.join(root,'qa/visual-v1.1/contrast-audit.json'),JSON.stringify(report,null,2));
await browser.close();
