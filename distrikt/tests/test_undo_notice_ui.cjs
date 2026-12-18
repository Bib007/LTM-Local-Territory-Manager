'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

const state={revision:'fictional-1',undo_available:true,undo_action:'loan.issue',profile:null};
const writes=[],listeners={};
let html=[];
const app={insertAdjacentHTML(where,markup){html.push(markup);},querySelector(){return null;}};
const ctx={state,page:'Forside',Navigation:{settingsSection:'general'},
 document:{addEventListener:(name,fn)=>{listeners[name]=fn;}},
 window:{requestAnimationFrame(){}},el:id=>id==='app'?app:null,openDialog:{generation:0},
 ui:key=>key,esc:value=>String(value),I18n:{attribute:()=>''},
 PendingSaves:{count:0},WriteGuard:{uncertain:false,needsReview:false,loginExpired:false},
 mutate:async(action,data)=>writes.push({action,revision:data.expected_revision}),
 toast(error){throw error;}
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../app/workspace.js'),'utf8')+';this.workspace=Workspace;',ctx);
const w=ctx.workspace;w.settingsNav=()=>'<nav></nav>';
const render=page=>{ctx.page=page;html=[];w.afterRender();return html.find(s=>s.includes('undoSettings'))||'';};
const click=(work,revision)=>listeners.click({target:{closest:()=>({dataset:{work,revision}})},preventDefault(){}});

(async()=>{
 for(const page of ['Forside','Udlevering','Opgaver','Rapporter']){
  assert.equal(render(page),'');
  await click('undo','fictional-1');assert.equal(writes.length,0);
 }
 assert.match(render('Indstillinger'),/Fortryd udlevering/);
 await click('undo','old-revision');assert.equal(writes.length,0);
 ctx.WriteGuard.uncertain=true;
 await click('undo','fictional-1');assert.equal(writes.length,0);
 ctx.WriteGuard.uncertain=false;
 await click('undo','fictional-1');
 assert.deepEqual(writes,[{action:'workflow.undo',revision:'fictional-1'}]);
 state.undo_available=false;assert.match(render('Indstillinger'),/data-revision="" disabled/);
 state.undo_available=true;state.profile={desk_only:true};
 assert.equal(render('Indstillinger'),'');
 await click('undo','fictional-1');assert.equal(writes.length,1);
 console.log('Settings-only undo and revision/write guards passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
