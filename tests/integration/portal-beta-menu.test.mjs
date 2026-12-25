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
