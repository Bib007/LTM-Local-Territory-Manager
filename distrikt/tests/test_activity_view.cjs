'use strict';
const assert=require('node:assert/strict');
const A=require('../app/activity-view.js');
for(const action of Object.keys(A.actions)){
 for(const lang of ['da','en']){
  const label=A.actionLabel({action},lang);
  assert.ok(label&&label!==action);
  assert.notEqual(label,A.actionLabel({action:'unknown.legacy'},lang));
 }
}
for(const action of ['history.grid.add','history.grid.edit','folder.set_many','loan.issue','loan.finish','setup.history-import.apply','ib.global.apply','card.numbering.undo'])assert.ok(A.actions[action]);
for(const action of ['__proto__','constructor','unknown.action'])assert.equal(A.actionLabel({action},'en'),'Older or unknown change');
const event={action:'history.grid.edit',at:'2026-12-15T12:00:00Z',actor_name:'Fiktiv <Person>',cards:['27'],details:[{module:'loans',id:'loan-id',card_id:'card-id',card_number:'27',operation:'updated',changes:[{field:'assigned',before:'2026-12-01',after:'2026-12-02'},{field:'unknown.field',before:'secret',after:'secret2'}]}]};
assert.match(A.format(event,'da').rows[0].changes[0],/Udleveringsdato/);
assert.match(A.format(event,'en').rows[0].changes[0],/Assignment date/);
assert.match(A.render([{...event,result_status:'recorded'}],{lang:'en'}),/Recorded/);
assert.match(A.render([{...event,result_status:'recorded'}],{lang:'da'}),/Registreret/);
const malformed={action:'unrecognized',details:{bad:true},cards:[{unsafe:true}],assignments:'bad',fields:{unsafe:true},changes:[null]};
assert.doesNotThrow(()=>A.render([null,malformed],{lang:'en'}));
assert.match(A.render([malformed],{lang:'en'}),/Actor not recorded/);
assert.doesNotMatch(A.render([malformed],{lang:'en'}),/Recorded|Shared login|\[object Object\]/);
assert.doesNotMatch(A.render([{...malformed,actor_hidden:true}],{lang:'en'}),/Actor not recorded/);
const current={cards:[{id:'card-id'}],loans:[{id:'loan-id',card_id:'card-id'}]};
const all=()=>true;
assert.equal(A.destination(event.details[0],current,all).id,'loan-id');
assert.equal(A.destination({...event.details[0],card_id:'wrong'},current,all),null);
assert.equal(A.destination({...event.details[0],module:'notes',id:'note-id'},{notes:[{id:'note-id'}]},(...rights)=>!rights.includes('notes.edit')).kind,'task-read');
assert.equal(A.destination(event.details[0],current,()=>false),null);
assert.equal(A.destination({...event.details[0],operation:'deleted'},current,all),null);
assert.equal(A.destination(event.details[0],{cards:[{id:'another',number:'27'}],loans:[]},all),null);
const html=A.render([event],{lang:'en',current,has:all});
assert.match(html,/Fiktiv &lt;Person&gt;/);
assert.doesNotMatch(html,/unknown\.field|secret2|history\.grid\.edit/);
assert.match(html,/Open related record/);
assert.doesNotMatch(A.render([event],{lang:'en',current,has:()=>false}),/Open related record/);
const compact=A.render([event],{lang:'en',current,has:all,compact:true});
assert.match(compact,/<details><summary>[\s\S]*Details<\/span><\/summary>/);
assert.doesNotMatch(compact.split('</summary>')[0],/Open assignment|data-activity-target|Assignment date/);
assert.match(compact.split('</summary>')[1],/Assignment date[\s\S]*Open assignment/);
assert.doesNotMatch(A.render([event],{lang:'en',current,has:()=>false,compact:true}),/data-activity-target/);
assert.match(A.render([event],{lang:'da',compact:true}),/Detaljer/);
assert.match(compact.split('</summary>')[0],/activityDot.*Assignment history corrected.*activityActor/);
assert.match(A.render([{...event,action:'loan.issue'}],{current,has:all,compact:true}),/<strong>Kort udleveret/);
const repeated=A.render([{...event,details:[event.details[0],event.details[0]]}],{lang:'en',current,has:all,compact:true});
assert.equal((repeated.match(/data-activity-target/g)||[]).length,1);
assert.doesNotMatch(A.render([{action:'history.grid.edit',cards:['27']}],{current,has:all,compact:true}),/data-activity-target/);

assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:true,position:'Udleveret'}]},'da'),'Gennemgået – kort beholdt');
assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:true,position:'Kort i kassen'}]},'en'),'Returned and completed');
assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:false,position:'Kort i kassen'}]},'en'),'Returned without completion');
assert.doesNotMatch(A.render([{action:'history.grid.add',fields:['unknown.field'],at:'2026-12-15T12:00:00Z'}]),/unknown\.field|history\.grid\.add/);
console.log('Activity presentation contracts passed');

 // Verify the mutation policy's named write actions, not just the formatter's own list.
 const policy=require('node:fs').readFileSync(require('node:path').join(__dirname,'../app/profile_policy.py'),'utf8');
 const groups=policy.slice(policy.indexOf('GROUPS={'),policy.indexOf('ACTIONS={'));
 const candidates=[...groups.matchAll(/:'([^']+)'/g)].flatMap(m=>m[1].split(' ')).filter(a=>!a.endsWith('.preview')&&!a.endsWith('.inspect'));
 for(const action of candidates)assert.ok(Object.hasOwn(A.actions,action),'Missing activity label: '+action);
 for(const action of ['delete','restore','recovery.purge','workflow.undo','setup.apply'])assert.ok(Object.hasOwn(A.actions,action),'Missing shared action: '+action);

assert.equal(A.actionLabel({action:'card.save',details:[{module:'cards',operation:'created'}]},'da'),'Distriktskort oprettet');
assert.equal(A.destination(event.details[0],{archived_cards:[{id:'card-id'}],loans:current.loans},all).kind,'archived-history');
assert.equal(A.destination(event.details[0],{archived_cards:[{id:'card-id'}],loans:current.loans},(...rights)=>!rights.includes('loans.view')),null);
assert.equal(A.destination(event.details[0],current,(...rights)=>!rights.includes('history.view')).kind,'history-read');
assert.equal(A.destination({module:'ib',id:'ib-id',card_id:'card-id',operation:'updated'},{...current,ib:[{id:'ib-id',card_id:'card-id'}]},(...rights)=>!rights.includes('ib.edit')).kind,'ib-read');
assert.equal(A.destination({module:'publishers',id:'p-id',operation:'updated'},{publishers:[{id:'p-id'}]},()=>false),null);
