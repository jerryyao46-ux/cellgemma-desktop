import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('../../web/theme-init.js', import.meta.url), 'utf8');
function run(saved, unavailable = false) {
  const context = {document: {documentElement: {dataset: {}}}, localStorage: {getItem() {if(unavailable) throw new Error('storage disabled'); return saved;}}};
  vm.runInNewContext(source, context);
  return context.document.documentElement.dataset.theme;
}
for (const [saved, expected] of [[null,'dark'],['','dark'],['invalid','dark'],['dark','dark'],['light','light']]) assert.equal(run(saved),expected);
assert.equal(run(null,true),'dark');
console.log('6 theme bootstrap cases passed: dark default, explicit preferences, invalid storage and disabled storage.');
