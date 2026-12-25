import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const ws=readFileSync(new URL('../../distrikt/app/workspace.js',import.meta.url),'utf8');
const app=readFileSync(new URL('../../distrikt/app/app.js',import.meta.url),'utf8');
const start=ws.indexOf(' separatePortalSettings(){'),end=ws.indexOf(' normalizeSettingsSection(){',start);

test('the Portal tab is HAOS Beta only and has its own hideable panel',()=>{
 const context={state:{settings:{portal_setup:{state:'setup'}}},ProfilesUI:{settingsAllowed:()=>true},UsageStatsUI:{}};
 runInNewContext('const settings={'+ws.slice(start,end)+'}; const keys=()=>settings.settingsTabs().map(([key])=>key).join(",");',context);
 assert.equal(runInNewContext('keys()',context),'general,areas,printing,usage,connections,import,data,sharing,users');
 context.state.haos_deployment_state='configured';
 assert.match(runInNewContext('keys()',context),/connections,portal,import/);
 context.ProfilesUI.settingsAllowed=key=>key!=='portal';
 assert.doesNotMatch(runInNewContext('keys()',context),/portal/);
 assert.match(app,/Workspace\.separatePortalSettings\(\)\?'':portalSetupSettings\(cfg\)/);
 assert.match(app,/id="settings-portal-page"/);
 assert.match(ws,/key==='portal'\?'settings-portal-page':'settings-'\+key/);
});

test('the globe opens Portal administration only when Portal is on and the operator can administer it', async()=>{
 const navigation=readFileSync(new URL('../../distrikt/app/navigation.js',import.meta.url),'utf8');
 const profiles=readFileSync(new URL('../../distrikt/app/profiles-ui.js',import.meta.url),'utf8');
 const workspace={actionableTasks:()=>[],remember:()=>{},menu:()=>{},restore:()=>{}};
 const context={
  state:{haos_deployment_state:'configured',settings:{portal_setup:{state:'disabled'}},
   profile:{permissions:['connections.manage']}},
  page:'Forside', Workspace:workspace, document:{querySelectorAll:()=>[],addEventListener:()=>{}},
  I18n:{text:String,escape:String,language:()=> 'da',attribute:()=>'',fixedLanguage:()=>true},
  esc:String, PresenceUI:{allowed:()=>false}, SettingsViewDrafts:{canLeave:()=>true}, closeRequested:async()=>{},
  el:()=>({open:false}), GeoUI:{}, render:()=>{},
 };
 const allowedMethods=profiles.slice(profiles.indexOf(' has(...rights)'),profiles.indexOf(' settings(){'));
 runInNewContext(`
  Object.assign(Workspace,{${ws.slice(ws.indexOf(' portalAdminEnabled(){'),end)}});
  const ProfilesUI={canAction:()=>false,${allowedMethods}};
  ${navigation}
  const nav=()=>Navigation.html();
  const go=()=>Navigation.go('2:3');
 `,context);
 const globe=/data-navigation="2:3"[^>]*>.*?<ellipse[^>]*>.*?sidebarNavLabel">Portal<\/span>/;
 assert.doesNotMatch(runInNewContext('nav()',context),globe);
 await runInNewContext('go()',context);
 assert.equal(context.page,'Forside');
 context.state.settings.portal_setup.state='setup';
 assert.match(runInNewContext('nav()',context),globe);
 await runInNewContext('go()',context);
 assert.equal(context.page,'Portal');
 assert.match(runInNewContext('nav()',context),/data-navigation="2:3"[^>]*aria-current="page"/);
 for(const profile of [{permissions:[]},{permissions:['connections.manage'],desk_only:true}]){
  context.page='Forside';
  context.state.profile=profile;
  assert.doesNotMatch(runInNewContext('nav()',context),globe);
  await runInNewContext('go()',context);
  assert.equal(context.page,'Forside');
 }
 context.state.profile={permissions:['connections.manage']};
 delete context.state.haos_deployment_state;
 assert.doesNotMatch(runInNewContext('nav()',context),globe);
});
