'use strict';
// Synthetic presence snapshots only: no user installation or network.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const context={state:{profile:{user:{id:'viewer'},permissions:['presence.view']}},document:{addEventListener(){}},
  el:()=>null,ui:x=>x,esc:x=>x.replaceAll('<','&lt;').replaceAll('>','&gt;'),events:[]};
vm.createContext(context);
for(const file of ['profiles-ui.js','usage-stats.js'])
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../app',file),'utf8'),context);
const run=code=>vm.runInContext(code,context);
run("PresenceUI.notice=(key,name)=>events.push(key+':'+name)");
assert.equal(run("ProfilesUI.pageAllowed('Indstillinger')"),true);
assert.equal(run("ProfilesUI.settingsAllowed('usage')"),true);
assert.equal(run("ProfilesUI.settingsAllowed('general')"),false);
assert.match(run('UsageStatsUI.html()'),/data-presence-history/);
assert.doesNotMatch(run('UsageStatsUI.html()'),/usagePresenceResult/);
assert.doesNotMatch(run('UsageStatsUI.html()'),/usageStatsResult|data-usage=/);
run('PresenceUI.accept([{id:"a", name:"A <fiktiv>"}],1000)');
assert.match(run('PresenceUI.names()'),/A &lt;fiktiv&gt;/);
assert.equal(context.events.length,0,'The initial snapshot must not announce historic activity');
run('PresenceUI.accept([{id:"a", name:"A <fiktiv>"},{id:"b",name:"B"},{id:"viewer",name:"Me"}],31000)');
assert.deepEqual(context.events,['{name} er nu aktiv i LTM.:B']);
run('for(let i=0;i<30;i++)PresenceUI.accept([{id:"a",name:"A"},{id:"b",name:"B"}],61000+i*30000)');
assert.equal(context.events.length,1,'Thirty repeat heartbeats and a rename must not notify');
run('PresenceUI.accept([{id:"a",name:"A"}],961000)');
assert.equal(context.events.at(-1),'{name} er ikke længere blandt de nyligt aktive.:B');
assert.equal(context.events.length,2);
run('PresenceUI.invalidate();PresenceUI.accept([],991000)');
assert.equal(context.events.length,2,'A failed request must not be interpreted as everyone leaving');
run('PresenceUI.accept([{id:"a",name:"A"}],1021000);PresenceUI.accept([],1201000)');
assert.equal(context.events.length,3,'A missed/old snapshot must not invent a transition');
run('PresenceUI.accept([{id:"a",name:"A"}],1231000);PresenceUI.accept({error:"fictional"},1261000);PresenceUI.accept([],1291000)');
assert.equal(context.events.length,4,'A malformed response must not be interpreted as logout');
run('state.profile.user.id="other";PresenceUI.accept([{id:"a",name:"A"}],1331000)');
assert.equal(context.events.length,4,'Account switches reset the baseline');
run('state.profile.permissions=[];PresenceUI.sync();PresenceUI.accept([{id:"z",name:"Z"}],1361000)');
assert.equal(run("ProfilesUI.settingsAllowed('usage')"),false);
assert.doesNotMatch(run('UsageStatsUI.html()'),/data-presence-history|data-usage=/);
assert.equal(context.events.length,4);
run('state.profile.permissions=["settings.manage","activity.view"];');
assert.match(run('UsageStatsUI.html()'),/usageStatsResult/);
assert.doesNotMatch(run('UsageStatsUI.html()'),/data-presence-history/);
run(`state.profile.permissions=['presence.view'];events.length=0;PresenceUI.sync();
PresenceUI.accept({users:[],epoch:'seed',cursor:0,events:[]},1400000);
PresenceUI.accept({users:[{id:'a',name:'A'}],epoch:'seed',cursor:1,events:[{seq:1,id:'a',name:'A',kind:'login'}]},1430000);`);
assert.deepEqual(context.events,['Loggede på LTM:A'],'Authenticated login suppresses the generic active notification');
run(`PresenceUI.accept({users:[{id:'a',name:'A'}],epoch:'seed',cursor:1,events:[{seq:1,id:'a',name:'A',kind:'login'}]},1460000);
PresenceUI.accept({users:[],epoch:'seed',cursor:2,signed_in:2,events:[{seq:2,id:'a',name:'A',kind:'logout'}]},1490000);`);
assert.deepEqual(context.events,['Loggede på LTM:A','Loggede af en LTM-session:A']);
assert.equal(run('PresenceUI.signedIn'),2);
assert.equal(run('PresenceUI.history.length'),2);
assert.equal(run('PresenceUI.history[0].key'),'Loggede af en LTM-session');
run(`PresenceUI.accept({users:[{id:'a',name:'A'}],epoch:'restart',cursor:1,events:[{seq:1,id:'a',name:'A',kind:'login'}]},1520000);`);
assert.equal(context.events.length,2,'A restarted server does not replay login notifications');
run(`PresenceUI.accept({users:[],epoch:'restart',cursor:2,events:[],history:[
 {seq:1,id:'a',name:'A',kind:'login',at:10},{seq:2,id:'a',name:'A',kind:'logout',at:20},
 {seq:2,id:'a',name:'A',kind:'logout',at:20}]},1550000)`);
assert.equal(run('PresenceUI.history.length'),2);
assert.equal(run('PresenceUI.history[0].at'),20);
assert.equal(context.events.length,2,'A restored history must not replay old toasts');
run(`PresenceUI.accept({users:[],epoch:'restart',cursor:3,online_count:2,events:[
 {seq:3,id:'a',name:'A',kind:'left',at:30,recent:false}]},1560000)`);
assert.equal(run('PresenceUI.onlineCount'),2);
assert.equal(run('PresenceUI.history[0].key'),'Forlod LTM','Late incremental entries are kept in history');
assert.equal(context.events.length,2,'A late incremental entry is not announced');
run(`PresenceUI.accept({users:[{id:'a',name:'A'}],epoch:'restart',cursor:4,events:[
 {seq:4,id:'a',name:'A',kind:'returned',at:31,recent:true}]},1570000)`);
assert.equal(run('PresenceUI.history[0].key'),'Tilbage i LTM');
assert.equal(context.events.at(-1),'Tilbage i LTM:A');
run(`PresenceUI.accept({users:[],epoch:'capacity',cursor:202,events:[],history:Array.from({length:202},(_,i)=>({seq:i+1,id:'a',name:'A',kind:'returned',at:i}))},1580000)`);
assert.equal(run('PresenceUI.history.length'),200);
assert.equal(run('PresenceUI.history.at(-1).seq'),3);
run('PresenceUI.invalidate()');
assert.equal(run('PresenceUI.onlineCount'),null);
console.log('Presence and analytics are separately authorized; snapshots, stale gaps and transitions passed.');
