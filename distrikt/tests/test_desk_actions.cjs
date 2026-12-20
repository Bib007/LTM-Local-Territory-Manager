'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const c={console,Date,Intl,Number,String,Math,Map,Set,JSON,Array,Object,Promise,setTimeout(){},clearTimeout(){},window:{addEventListener(){}},document:{getElementById(){return {addEventListener(){}};},querySelectorAll(){return [];},addEventListener(){},querySelector(){return {content:'FICTIONAL'};}},AdminUI:{selected:new Set()}};
vm.createContext(c);const read=n=>fs.readFileSync(path.join(__dirname,'../app',n),'utf8');vm.runInContext(read('i18n.js'),c);const source=read('app.js');vm.runInContext(source.slice(0,source.indexOf('(async()=>{try{await refresh();')),c);const run=s=>vm.runInContext(s,c);
run(`state={today:'2026-10-17',cards:['a','b','c','d','folder','blocked','box'].map((id,i)=>({id,number:String(i+1),in_folder:['folder','blocked'].includes(id),front_revision:id==='blocked',addresses:[],kind:'By'})),publishers:[{id:'p1',name:'Fiktiv <A>'},{id:'p2',name:'Fiktiv B'},{id:'p3',name:'Fiktiv B'}],loans:[{id:'l1',card_id:'a',publisher_id:'p1',assigned:'2026-10-01'},{id:'l2',card_id:'b',publisher_id:'p2',assigned:'2026-10-01'},{id:'l3',card_id:'c',publisher_id:'p2',assigned:'2026-10-01'},{id:'l4',card_id:'d',publisher_id:'p3',assigned:'2026-10-01'},{id:'old',card_id:'box',publisher_id:'p2',assigned:'2026-09-01',returned:'2026-09-03'}],areas:[],settings:{require_revision:true}}`);
assert.equal(run("cardLocation(card('a'))"),'issued');assert.equal(run("cardLocation(card('folder'))"),'folder');assert.equal(run("cardLocation(card('box'))"),'box');assert.match(run("quickLoanAction(card('a'))"),/data-id="l1"/);assert.match(run("quickLoanAction(card('folder'))"),/data-action="issue"/);assert.match(run("quickLoanAction(card('blocked'))"),/disabled/);assert.match(run("quickLoanAction(card('box'))"),/Assign from the storage box/);
// A successful manual availability check is not a pairing. It must not
// change either the paper desk or the available card actions.
for(const lang of ['da','en']){
 run(`I18n.set('${lang}'); deskTab='Udlever'; query=''; selected='folder';state.settings.folder_minimum=1`);
 run("state.settings.portal_setup={state:'disabled'}");
 const paper=run('home()');
 assert.match(paper,/data-status="Kort i mappen"/);
 assert.match(paper,/data-card-row="folder"/);
 const issue=run("quickLoanAction(card('folder'))");
 assert.match(issue,/data-action="issue"/);
 assert.doesNotMatch(issue,/disabled/);
 assert.doesNotMatch(paper,/Klar til digital udlevering|Ready for digital (issue|assignment)|data-action="[^"]*(digital|reserv)/i);
 run("state.settings.portal_setup={state:'setup',can_test_connection:true,last_probe:'verified'}");
 assert.equal(run('home()'),paper);
 assert.equal(run("quickLoanAction(card('folder'))"),issue);
}
for(const lang of ['da','en']){run(`I18n.set('${lang}');query='';selected='folder'`);const html=run('publisherReturns()');assert.equal((html.match(/class="publisherReturnGroup"/g)||[]).length,3,'Same-named publishers retain separate groups');assert.equal((html.match(/data-action="return"/g)||[]).length,5,'Four list returns plus the selected side action');assert.ok(html.indexOf('Fiktiv B')<html.indexOf('Fiktiv &lt;A&gt;'),'Two-card group first');assert.doesNotMatch(html,/>Fiktiv <A>/);assert.doesNotMatch(html,/data-id="old"/);assert.equal(run('selected'),'b');run("query='<a>'");const filtered=run('publisherReturns()');assert.equal((filtered.match(/class="publisherReturnGroup"/g)||[]).length,1);assert.equal(run('selected'),'a');run("query='nonexistent'");assert.equal(run('publisherReturns().includes(\'publisherReturnGroup\')'),false);assert.equal(run('selected'),'');}
// Publisher returns should use the same visible row highlight as the district-card list.
for(const id of ['a','b','c','d']){
 run(`I18n.set('da');query='';selected='${id}'`);
 const html=run('publisherReturns()');
 const highlighted=[...html.matchAll(/<tr\b(?=[^>]*\bclass="cardRow selected")(?=[^>]*\bdata-card-row="([^"]+)")(?=[^>]*\baria-selected="true")[^>]*>/g)];
 assert.equal(highlighted.length,1,`Exactly one highlighted row for ${id}`);
 assert.equal(highlighted[0][1],id);
}
run("query='Fiktiv <A>';selected='b'");
const filteredSelection=run('publisherReturns()');
assert.equal(run('selected'),'a','A filtered list should select its first visible card');
assert.match(filteredSelection,/<tr\b(?=[^>]*\bclass="cardRow selected")(?=[^>]*\bdata-card-row="a")(?=[^>]*\baria-selected="true")[^>]*>/);
run("query='nonexistent'");
assert.doesNotMatch(run('publisherReturns()'),/class="cardRow selected"/);

console.log('Desk actions: canonical location, blocked issue, active-loan IDs, publisher counts/order, separate equal names, escaping, name search and filtered selection passed.');
