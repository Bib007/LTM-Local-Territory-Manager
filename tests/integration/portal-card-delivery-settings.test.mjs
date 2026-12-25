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

test('filter for locally staged Portal cards never labels blocked or locally assigned cards as available',()=>{
 const context={state:{haos_pairing_state:'paired',settings:{portal_setup:{state:'setup',planned_portal_cards:['A','B','C','D','F']}}},
   folderEnabled:()=>true,loanFor:id=>id==='C'?{}:null,ui:String};
 const match=app.split('\n').find(line=>line.startsWith('const cardMatchesStatus='));
 const scope=app.slice(app.indexOf('function portalPlanIds('),app.indexOf('function quickLoanAction('));
 const statuses=app.split('\n').find(line=>line.startsWith('function territoryStatuses('));
 runInNewContext(`
  const position=()=> 'Kort i kassen';
  ${match}
  ${scope}
  ${statuses}
  const cards=[{id:'A'},{id:'B',haos_portal_hold:'pending'},{id:'C'},{id:'D',in_folder:true},{id:'E'},{id:'F',haos_paper_blocked:true,haos_portal_publication:'group'},
   {id:'G',haos_paper_blocked:true,haos_portal_publication:'unconfirmed'}];
  const visible=()=>cards.filter(row=>cardMatchesStatus(row,'Portal: klargjort lokalt')).map(row=>row.id).join(',');
  const published=()=>cards.filter(row=>cardMatchesStatus(row,'Portal: udgivet til gruppe')).map(row=>row.id).join(',');
  const paper=()=>cards.filter(row=>cardMatchesStatus(row,'Ledige kort')).map(row=>row.id).join(',');
  const shown=()=>territoryStatuses().includes('Portal: klargjort lokalt');
 `,context);
 assert.equal(runInNewContext('shown()',context),true);
 assert.equal(runInNewContext('visible()',context),'A');
 assert.equal(runInNewContext('published()',context),'F');
 assert.doesNotMatch(runInNewContext('paper()',context),/[FG]/);
 context.state.haos_pairing_state='unconfirmed';
 assert.equal(runInNewContext('published()',context),'');
 context.state.haos_pairing_state='paired';
 context.state.settings.portal_setup.state='disabled';
 assert.equal(runInNewContext('shown()',context),false);
 assert.equal(runInNewContext('visible()',context),'');
});
