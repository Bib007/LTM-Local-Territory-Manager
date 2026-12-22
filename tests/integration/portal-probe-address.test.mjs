import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const source=readFileSync(new URL('../../distrikt/app/app.js',import.meta.url),'utf8');
const start=source.indexOf('function syncPortalConnectionAddress(');
const end=source.indexOf('async function testPortalConnection(',start);
assert.ok(start>=0&&end>start);

test('changing the Portal address removes the old result without probing',()=>{
  let input;
  const cancelled=[];
  const output={textContent:'Earlier test verified the saved address.',dataset:{}};
  const context={document:{addEventListener(name,fn){assert.equal(name,'input');input=fn;}},
    I18n:{text:x=>x},PortalProbeDisplay:{cancel:x=>cancelled.push(x)}};
  const handle=source.split('\n').find(line=>line.startsWith("document.addEventListener('input',e=>{"));
  assert.ok(handle);
  runInNewContext(source.slice(start,end)+'\n'+handle,context);
  const target={id:'portalBrowserOrigin',defaultValue:'https://old.example.test',
    value:'https://new.example.test',closest:()=>({querySelector:()=>output})};
  input({target});
  assert.equal(cancelled[0],output);
  assert.match(output.textContent,/Gem Portaladressen/);
  target.value='  https://old.example.test ';
  input({target});
  assert.equal(output.textContent,'');
  assert.equal(cancelled.length,1);
});
