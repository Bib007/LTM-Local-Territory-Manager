import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const app=readFileSync(new URL('../../distrikt/app/app.js',import.meta.url),'utf8');
const i18n=readFileSync(new URL('../../distrikt/app/i18n.js',import.meta.url),'utf8');
const start=app.indexOf('function portalCardDeliverySettings(');
const end=app.indexOf('function portalSetupSettings(',start);
assert.ok(start>=0&&end>start);

test('the existing connections page distinguishes waiting from verified Portal delivery in both languages',()=>{
 const context={document:{addEventListener(){}},localStorage:{getItem:()=>null,setItem(){}},
  cards:[{id:'one',number:'1 < 3'},{id:'two',number:'2'},{id:'three',number:'3'}],
  statuses:{one:'awaiting_receipt',two:'portal_received',three:'unknown',hidden:'portal_received'}};
 runInNewContext(i18n+'\nconst ui=(s)=>I18n.label(s); const esc=(s)=>I18n.escape(s);\n'+app.slice(start,end),context);
 assert.match(app,/portalCardDeliverySettings\(state\.cards,state\.portal_card_delivery\)/);
 assert.equal(runInNewContext('portalCardDeliverySettings(cards,undefined)',context),'');
 const render=(language)=>runInNewContext(
   `I18n.current='${language}';portalCardDeliverySettings(cards,statuses)`,context);
 const da=render('da'),en=render('en');
 assert.match(da,/<strong>1 &lt; 3<\/strong>.*Afventer kvittering fra Portal/);
 assert.match(da,/<strong>2<\/strong>.*Portal har modtaget kortet/);
 assert.doesNotMatch(da,/<strong>3<\/strong>|hidden/);
 assert.match(en,/lang="en">Waiting for Portal receipt/);
 assert.match(en,/lang="en">Portal received the territory/);
});
