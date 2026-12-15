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
const current={cards:[{id:'card-id'}],loans:[{id:'loan-id',card_id:'card-id'}]};
const all=()=>true;
assert.equal(A.destination(event.details[0],current,all).id,'loan-id');
assert.equal(A.destination(event.details[0],current,()=>false),null);
assert.equal(A.destination({...event.details[0],operation:'deleted'},current,all),null);
assert.equal(A.destination(event.details[0],{cards:[{id:'another',number:'27'}],loans:[]},all),null);
const html=A.render([event],{lang:'en',current,has:all});
assert.match(html,/Fiktiv &lt;Person&gt;/);
assert.doesNotMatch(html,/unknown\.field|secret2|history\.grid\.edit/);
assert.match(html,/Open related record/);
assert.doesNotMatch(A.render([event],{lang:'en',current,has:()=>false}),/Open related record/);
assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:true,position:'Udleveret'}]},'da'),'Gennemgået – kort beholdt');
assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:true,position:'Kort i kassen'}]},'en'),'Returned and completed');
assert.equal(A.actionLabel({action:'loan.finish',assignments:[{complete:false,position:'Kort i kassen'}]},'en'),'Returned without completion');
assert.doesNotMatch(A.render([{action:'history.grid.add',fields:['unknown.field'],at:'2026-12-15T12:00:00Z'}]),/unknown\.field|history\.grid\.add/);
console.log('Activity presentation contracts passed');
