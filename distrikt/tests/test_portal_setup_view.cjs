const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const app = fs.readFileSync(path.join(__dirname, '../app/app.js'), 'utf8');
const renderer = app.slice(app.indexOf('const PortalProbeDisplay='), app.indexOf('async function testPortalConnection('));
let now=1000, callTimer=0;
const scheduled=new Map();
const scope = {state:{}, document:{addEventListener() {}}, ui: value => value, esc: value => value.replaceAll('"', '&quot;').replaceAll('<', '&lt;'),
    Date:{now:()=>now}, performance:{now:()=>now},
    setTimeout:(fn,delay)=>{ const id=++callTimer;scheduled.set(id,{fn,delay});return id; },
    clearTimeout:id=>scheduled.delete(id)};
const workspace = fs.readFileSync(path.join(__dirname, '../app/workspace.js'), 'utf8');
const pairing = workspace.slice(workspace.indexOf(' portalPairingLabel(){'), workspace.indexOf(' portalSetupNotice(){'));
assert.ok(pairing.includes('haos_pairing_state'));
vm.runInNewContext('const Workspace={'+pairing+'};\n'+renderer+'\nvar expiry=PortalProbeDisplay;', scope);
const show = scope.portalSetupSettings;
assert.equal(show({}), '');
const disabled = show({portal_setup:{state:'disabled'}});
assert.match(disabled, /portalEnableForm/);
assert.match(disabled, /Portal er slået fra i Desktop/);
assert.doesNotMatch(disabled, /portalAddressForm|portalBrowserOrigin|synkroniseret/);
const setup = show({portal_setup:{state:'setup',origin:'<test"'}});
assert.match(setup, /portalAddressForm/);
assert.match(setup, /aria-describedby="portalPauseScope"/);
assert.match(setup, /Det er ikke et nødstop for Portal/);
assert.doesNotMatch(disabled, /portalDisableForm|portalPauseScope/);
for (const state of ['paired', 'decommissioning', 'offline']) {
    assert.equal(show({portal_setup:{state,can_test_connection:true}}), '',
                 'Local setup controls must not double as paired shutdown controls');
}
assert.match(app,/case 'portalDisableForm':await mutate\('portal\.setup\.disable',\{\},\{close:false,message:I18n\.text\('Den lokale Portalopsætning er sat på pause\.'\)\}\)/);
assert.match(setup, /&lt;test&quot;/);
assert.doesNotMatch(setup, /portalEnableForm|<test/);
console.log('Portal settings view: hidden, disabled and setup states passed');
assert.doesNotMatch(disabled + setup, /data-portal-connection-test/);
const provisioned = show({portal_setup:{state:'setup',origin:'',can_test_connection:true}});
assert.match(provisioned,/data-portal-connection-test/);
assert.match(provisioned,/role="status" data-portal-connection-result/);

vm.runInNewContext(app.slice(app.indexOf('async function testPortalConnection('),
    app.indexOf('function useProvisionedPortalOrigin(')), scope);
(async () => {
    let calls = 0, release;
    scope.I18n = {text: value => value, errorContent: (node,error) => {node.textContent=error.message;}};
    scope.api = async (url, body) => {
        assert.equal(url,'/api/portal/connection-test');
        assert.equal(Object.keys(body).length,0);
        calls++;
        return {json: () => new Promise(resolve => { release = resolve; })};
    };
    const output = {textContent:'',isConnected:true};
    const address = {defaultValue:'https://saved.example.test',value:'https://draft.example.test'};
    const button = {disabled:false,isConnected:true,
        closest: () => ({querySelector: selector => selector==='#portalBrowserOrigin'?address:output})};
    await scope.testPortalConnection(button);
    assert.equal(calls,0);
    assert.equal(output.textContent,'Gem Portaladressen, før du tester forbindelsen.');
    address.value=address.defaultValue;
    const request = scope.testPortalConnection(button);
    await scope.testPortalConnection(button);
    assert.equal(calls,1);
    release({ok:true,result:{transport:'verified'}});
    await request;
    assert.equal(button.disabled,false);
    assert.match(output.textContent,/Portal svarede Desktop sikkert.*Testen ændrer ikke synkroniseringen/);
    assert.equal(calls,1);
    const timer=[...scheduled.values()][0];
    assert.ok(timer.delay>0&&timer.delay<=300000);
    now+=300000;
    timer.fn();
    assert.match(output.textContent,/tjekket er udløbet/);
    assert.equal(calls,1);
    scheduled.clear();
    const unreachable = scope.testPortalConnection(button);
    await Promise.resolve();
    release({ok:true,result:{transport:'unreachable'}});
    await unreachable;
    assert.equal(output.textContent,'Midlertidigt offline. Portal svarede ikke. Prøv igen senere.');
    const contacted = scope.testPortalConnection(button);
    await Promise.resolve();
    release({ok:true,result:{transport:'fixture_quarantined'}});
    await contacted;
    assert.equal(output.textContent,'Portal svarede sikkert. Synkronisering er stadig slået fra.');
    assert.equal(button.disabled,false);
    assert.ok([...scheduled.values()].some(t=>t.delay>0&&t.delay<=300000));
    const edited = scope.testPortalConnection(button);
    await Promise.resolve();
    address.value='https://draft.example.test';
    release({ok:true,result:{transport:'verified'}});
    await edited;
    assert.equal(output.textContent,'Gem Portaladressen, før du tester forbindelsen.');
    assert.equal(button.disabled,false);
    address.value=address.defaultValue;
    const stale = scope.testPortalConnection(button);
    await Promise.resolve();
    output.isConnected=false;
    release({ok:true,result:{transport:'verified'}});
    await stale;
    assert.match(output.textContent,/Tester Portalforbindelsen/);
})().catch(error => { console.error(error); process.exitCode = 1; });
for(const [last_probe,copy] of [['verified','Seneste test: Portal svarede Desktop sikkert.'],
    ['unverified','Forbindelsen kunne ikke bekræftes ved seneste test.'],
    ['unreachable','Midlertidigt offline ved seneste test. Portal svarede ikke.'],
    ['fixture_quarantined','Seneste test nåede Portal. Synkronisering er stadig slået fra.']]){
    const settings={state:'setup',can_test_connection:true,last_probe,last_probe_remaining_ms:1000};
    scope.expiry.remember(settings,scope.expiry.clock());
    assert.ok(show({portal_setup:settings}).includes(copy));
    now+=1000;
    assert.match(show({portal_setup:settings}), /tjekket er udløbet/);
}
assert.doesNotMatch(show({portal_setup:{state:'setup',can_test_connection:true,last_probe:'<test>'}}),/<test>/);

const publisherForm = app.split('\n').find(line => line.startsWith('function editPublisher('));
assert.ok(publisherForm);
const publisher = {
    ui: value => value, esc: value => String(value),
    I18n: {text: value => value, language: () => 'da'},
    ProfilesUI: {has: () => true}, publisherRoleLabels: {'':'Ingen'},
    formEnd: () => '', openDialog: html => { publisher.html=html; },
};
vm.runInNewContext(publisherForm, publisher);
for(const portal_setup of [{state:'disabled'},{state:'setup',last_probe:'verified'}]){
    publisher.state={profile:{},settings:{portal_setup},publishers:[]};
    publisher.editPublisher();
    assert.match(publisher.html, /<label for="publisherNameField">Navn<\/label><input id="publisherNameField" name="name"/);
    assert.match(publisher.html, /<label for="publisherGroupField">Tjenestegruppe<\/label><input id="publisherGroupField" name="group"[^>]+list="publisherGroups"/);
    assert.match(publisher.html, /<label for="publisherGroupRole">Gruppefunktion<\/label><select id="publisherGroupRole" name="group_role" aria-describedby="publisherLocalRoleHint"/);
    assert.match(publisher.html, /<p id="publisherLocalRoleHint" class="hint">Tjenestegruppe og funktion giver ikke adgang/);
    assert.doesNotMatch(publisher.html, /type="email"|name="email"|portal_email|portal-account|invitation/i);
}

const adminRenderer=app.slice(app.indexOf('function securePortalMailEntry('), app.indexOf('function settingsPage()'));
let allowAdmin=true;
scope.ProfilesUI={pageAllowed: page=>page==='Portal'&&allowAdmin};
scope.portalPublisherPreview=()=>'<form id="portalPublisherPreviewForm"></form>';
scope.portalFixtureProposalInbox=()=>''; // Normal admin work does not depend on fixture state.
vm.runInNewContext(adminRenderer,scope);
scope.state={settings:{portal_setup:{state:'setup',origin:'https://example.test',can_test_connection:true,can_preview_publisher:true}}};
const administrativeState=scope.state.settings.portal_setup;
scope.state.settings.portal_setup={...administrativeState,state:'disabled',can_manage_origin:true,can_manage_invite_mail:true};
assert.match(scope.portalAdminPage(), /data-portal-admin-page[\s\S]*portalEnableForm/);
assert.doesNotMatch(scope.portalAdminPage(), /portalAddressForm|portalDisableForm|data-portal-origin-policy|data-portal-mail-setting|portalPublisherPreviewForm/);
const settingsShortcut=show(scope.state.settings,{location:'settings'});
assert.match(settingsShortcut,/data-navigation="2:3"/);
assert.doesNotMatch(settingsShortcut,/portalEnableForm/);
scope.state.settings.portal_setup=administrativeState;
const admin=scope.portalAdminPage();
assert.match(admin, /Forbind Desktop og Portal/);
assert.match(admin, /Invitationer og adgang/);
assert.match(admin, /portalAddressForm/);
assert.match(admin, /data-portal-connection-test aria-describedby="portalConnectionTestScope"/);
assert.match(admin, /Test forbindelsen mellem Desktop og Portal/);
assert.match(admin, /Den tjekker ikke invitationer, login eller om Portal kan hente Mine distrikter, Ledige kort eller Min gruppe/);
assert.doesNotMatch(admin,/data-use-provisioned-portal-origin/);
scope.state.settings.portal_setup.provisioned_origin='https://betaportal.localterritorymanager.com';
assert.match(scope.portalAdminPage(),/data-use-provisioned-portal-origin/);
scope.state.settings.portal_setup.origin=scope.state.settings.portal_setup.provisioned_origin;
assert.doesNotMatch(scope.portalAdminPage(),/data-use-provisioned-portal-origin/);
assert.equal((admin.match(/portalPublisherPreviewForm/g)||[]).length,1);
assert.match(admin, /portalDisableForm/);
assert.doesNotMatch(admin, /portalCardPlanForm|portalCardIssueForm|fiktiv/);
assert.doesNotMatch(admin,/data-portal-mail-setting/);
assert.doesNotMatch(admin,/data-portal-origin-policy/);
scope.state.settings.portal_setup.can_manage_origin=true;
assert.match(scope.portalAdminPage(),/data-portal-origin-policy/);
assert.match(scope.portalAdminPage(),/data-portal-origin-action="save" disabled/);
assert.match(scope.portalAdminPage(),/Start med Hent adgangsstatus.*skal den klargøres særskilt.*Kontrollér Aktiv adgang/);
scope.state.settings.portal_setup.can_manage_invite_mail=true;
scope.window={isSecureContext:false,location:{protocol:'http:',hostname:'ha.local'}};
assert.match(scope.portalAdminPage(),/data-portal-mail-setting="use_existing" hidden/);
assert.match(scope.portalAdminPage(),/Start med Vis mailstatus.*Behold de gamle mailfelter i Home Assistant/);
assert.doesNotMatch(scope.portalAdminPage(),/type="password"|api.key|credential/i);
assert.match(scope.portalAdminPage(),/beskyttet lokal forbindelse/);
scope.window={isSecureContext:true,location:{protocol:'http:',hostname:'127.0.0.1'}};
assert.match(scope.portalAdminPage(),/type="password" maxlength="512"/);
assert.doesNotMatch(scope.portalAdminPage(),/id="portalBrevoKey"[^>]+value=/);
assert.match(scope.portalAdminPage(),/data-portal-mail-setting="configure"/);
scope.state.settings.portal_setup.can_preview_publisher=false;
assert.doesNotMatch(scope.portalAdminPage(),/portalPublisherPreviewForm/);
allowAdmin=false;
assert.equal(scope.portalAdminPage(),'');

const pin='ab'.repeat(32);
allowAdmin=true;
scope.state={haos_pairing_state:'setup',settings:{portal_setup:{state:'setup',desktop_setup_fingerprint:pin}}};
assert.match(scope.portalAdminPage(),new RegExp(`<code[^>]*>${pin}</code>`));
scope.state.settings.portal_setup.can_stage_first_pairing=true;
scope.window={isSecureContext:false,location:{protocol:'http:',hostname:'ha.local'}};
assert.doesNotMatch(scope.portalAdminPage(),/portalFirstPairingForm/);
scope.window={isSecureContext:true,location:{protocol:'http:',hostname:'127.0.0.1'}};
assert.match(scope.portalAdminPage(),/portalFirstPairingForm/);
assert.match(scope.portalAdminPage(),/portal_pin_confirmed" type="checkbox" required/);

assert.doesNotMatch(scope.portalAdminPage(),/data-first-pairing-reviewed/);
assert.match(scope.portalAdminPage(), /<ol aria-label="Trin for første parring">\s*<li data-first-pairing-step="review" aria-current="step">.*<\/li>\s*<li data-first-pairing-step="portal">.*godkend parringen dér\.<\/li>\s*<li>.*genstarte Desktop/);
scope.state.settings.portal_setup.first_pairing_reviewed=true;
assert.match(scope.portalAdminPage(),/data-first-pairing-reviewed[^>]*>.*Appsene er ikke parret endnu/);
assert.match(scope.portalAdminPage(), /data-first-pairing-step="portal" aria-current="step"/);
assert.doesNotMatch(scope.portalAdminPage(), /data-first-pairing-step="review" aria-current/);
assert.doesNotMatch(show(scope.state.settings),/data-desktop-pairing-identity|data-first-pairing-reviewed/);
for (const state of ['paired','failed']) {
    scope.state.haos_pairing_state=state;
    assert.doesNotMatch(scope.portalAdminPage(),/data-desktop-pairing-identity/);
}
scope.state.haos_pairing_state='setup';
scope.state.settings.portal_setup.desktop_setup_fingerprint='<invalid>';
assert.doesNotMatch(scope.portalAdminPage(),/data-desktop-pairing-identity|<invalid>/);

const test=require('node:test');
test('the ordinary confirmed invitation submits one request and reports access only after its receipt',async()=>{
 const begin=app.indexOf('function portalInvitationMailAction(');
 const end=app.indexOf("document.addEventListener('submit',async event=>{",begin);
 const action=app.indexOf("document.addEventListener('click',async event=>{\n const button=event.target.closest('[data-publisher-confirm]');");
 const stop=app.indexOf('function portalCardDeliverySettings(',action);
 assert.ok(begin>0&&end>begin&&action>end&&stop>action);
 const address='fictional-review@example.invalid';
 for(const attempt of [
  {receipt:{status:'mail_accepted',activation:'enabled'},withdraw:true},
  {receipt:{status:'mail_accepted',activation:'enabled'},withdraw:true,allowlist:true},
  {receipt:{status:'recipient_reviewed',recipient:address,confirmation:'final-reviewed'},unreviewed:true},
  {receipt:{status:'mail_accepted',activation:'unconfirmed'},unknown:true},
  {receipt:{status:'mail_accepted'},unknown:true},
  {receipt:{status:'mail_unknown',activation:'enabled'}},
  {receipt:{status:'mail_rejected',activation:'enabled'}},
  {receipt:{status:'mail_not_sent'}},
  {receipt:{status:'mail_accepted'},legacy:true},
  {receipt:{status:'mail_accepted'},reset:true},
  {receipt:{status:'mail_accepted',activation:'enabled'},cancel:true},
  {receipt:{status:'mail_accepted',activation:'enabled'},stale:true},
  {receipt:{status:'mail_accepted',activation:'enabled'},wrong:true},
  {receipt:{status:'mail_accepted',activation:'enabled'},expired:true},
 ]){
  let handle,calls=[],prompts=[];
  const output={dataset:{},focus(){}};
  const manual={value:attempt.wrong?'different@example.invalid':address,checkValidity:()=>true,focus(){}};
  const select={value:'fictional-one',selectedOptions:[{textContent:'Fictional person'}]};
  const submit={focus(){}},ordinary={dataset:{}};
  const activate={hidden:true,dataset:{}},withdraw={hidden:true,dataset:{}};
  const form={elements:{publisher_id:select,review_recipient:manual,recipient:manual},isConnected:true,
   dataset:{portalAccessStage:'unapproved'},querySelector(x){
    return {'[data-publisher-preview]':output,'button[type="submit"]':submit,
     '[data-publisher-confirm]:not([data-send-invite-mail])':ordinary,
     '[data-publisher-access="enabled"]':activate,'[data-publisher-access="disabled"]':withdraw}[x];
   }};
  const button={dataset:{permit:'test-reviewed'},hidden:false,disabled:false,form,hasAttribute:()=>true,before(){}};
  const portalInvitePermits=new WeakMap([[form,{permit:'test-reviewed',manualAddress:!attempt.allowlist,recipient:attempt.unreviewed?null:address,
   publisherId:attempt.stale?'fictional-two':select.value,reviewedAt:Date.now()-(attempt.expired?61000:0),
   reset:attempt.reset===true,activateAfterMail:!attempt.legacy&&!attempt.reset}]]);
  const context={portalInvitePermits,I18n:{text:x=>x},Date,
   document:{addEventListener:(_,fn)=>{handle=fn;}},
   window:{confirm:message=>{prompts.push(message);return !attempt.cancel&&!attempt.unreviewed;}},
   clearPortalMail(){portalInvitePermits.delete(form);delete button.dataset.permit;button.hidden=true;},
   api:async(path,body)=>{calls.push([path,{...body}]);return {json:async()=>attempt.receipt};}};
  vm.runInNewContext(app.slice(begin,end)+app.slice(action,stop),context);
  const event={target:{closest:()=>button}};
  await handle(event);
  await handle(event);
  if(attempt.unreviewed){
   assert.deepEqual(calls,[['/api/portal/publisher-confirm',{confirmation:'test-reviewed',review_recipient:address}]]);
   assert.equal(manual.readOnly,true);
   assert.equal(button.textContent,'Send invitation og aktivér adgang');
   assert.equal(prompts.length,1);
   continue;
  }
  const prevented=attempt.cancel||attempt.stale||attempt.wrong||attempt.expired;
  if(prevented){assert.deepEqual(calls,[]);continue;}
  assert.equal(prompts.length,1);
  assert.match(prompts[0],/fictional-review@example\.invalid/);
  assert.deepEqual(calls,[['/api/portal/publisher-confirm',{confirmation:'test-reviewed',recipient:address,
   ...(attempt.legacy||attempt.reset?{}:{activate:true})}]]);
  assert.equal(withdraw.hidden,!attempt.withdraw);
  assert.equal(activate.hidden,!attempt.legacy&&!attempt.reset);
  if(attempt.withdraw)assert.match(output.textContent,/Portal-adgang er aktiveret/);
  else assert.doesNotMatch(output.textContent,/Portal-adgang er aktiveret/);
  if(attempt.unknown)assert.match(output.textContent,/Aktiveringen er ikke bekræftet/);
 }
});

test('the paired address shortcut submits the existing local form only when authorized and active',()=>{
 const begin=app.indexOf('function useProvisionedPortalOrigin(');
 const end=app.indexOf("document.addEventListener('click',event=>{",begin);
 let submits=0, sync=0, allowed=true;
 const address={value:'old address'};
 const form={dataset:{},querySelector:()=>address,requestSubmit(){submits++;}};
 const button={closest:()=>form};
 const setup={state:'setup',provisioned_origin:'https://betaportal.localterritorymanager.com'};
 const context={page:'Portal',state:{settings:{portal_setup:setup}},
  ProfilesUI:{pageAllowed:()=>allowed},syncPortalConnectionAddress(input){assert.equal(input,address);sync++;}};
 vm.runInNewContext(app.slice(begin,end),context);
 context.useProvisionedPortalOrigin(button);
 assert.equal(address.value,setup.provisioned_origin);
 assert.equal(submits,1);
 assert.equal(sync,1);
 setup.state='disabled';
 context.useProvisionedPortalOrigin(button);
 setup.state='setup';
 allowed=false;
 context.useProvisionedPortalOrigin(button);
 allowed=true;
 form.dataset.saving='yes';
 context.useProvisionedPortalOrigin(button);
 assert.equal(submits,1);
});
test('new mail key is confirmed once, submitted only on a secure page and cleared',async()=>{
 const begin=app.indexOf("document.addEventListener('click',async event=>{\n const button=event.target.closest?.('[data-portal-mail-setting]');");
 const finish=app.indexOf('const PORTAL_ORIGIN_NAMES',begin);
 let click,requests=[];
 const key={value:'fictional-provider-key-only-for-tests',focus(){}};
 const controls=['status','use_existing','pause','resume','configure'].map(name=>({
  dataset:{portalMailSetting:name},hidden:false,disabled:false,closest:()=>panel
 }));
 const output={};
 const panel={isConnected:true,querySelector(selector){
  if(selector==='#portalBrevoKey')return key;
  if(selector==='[data-portal-mail-setting-result]')return output;
  return controls.find(c=>selector.includes('"' + c.dataset.portalMailSetting + '"'));
 },querySelectorAll:()=>controls};
 const context={window:{isSecureContext:false,location:{protocol:'http:',hostname:'ha.local'},confirm:()=>true},
  document:{addEventListener:(_,handler)=>{click=handler;},getElementById:()=>null},
  I18n:{text:x=>x},api:async(path,body)=>{
   assert.equal(key.value,'');
   requests.push([path,body.action,body.key]);
   return {json:async()=>({mode:'reviewed'})};
  }};
 const secure=app.slice(app.indexOf('function securePortalMailEntry('),app.indexOf('function portalMailSettings('));
 vm.runInNewContext(secure+app.slice(begin,finish),context);
 const event={target:{closest:()=>controls[4]}};
 await click(event);
 assert.equal(requests.length,0);
 context.window.isSecureContext=true;
 context.window.location.hostname='127.0.0.1';
 await click(event);
 assert.deepEqual(requests,[['/api/portal/invite-mail-settings','configure','fictional-provider-key-only-for-tests']]);
 assert.equal(key.value,'');
 assert.match(output.textContent,/Ingen mail er sendt/);
});

test('IB inbox scopes replies to the selected review and does not retry an uncertain decision',async()=>{
 const begin=app.indexOf("document.addEventListener('click',async event=>{\n const button=event.target.closest('[data-fictional-ib]');");
 assert.ok(begin>=0);
 const handlers=app.slice(begin,app.indexOf('function hidePortalInviteCode',begin));
 const handlersByType=[];
 let respond, calls=[];
 const select={value:'A'}, output={textContent:'',dataset:{}}, invite={textContent:'unchanged'};
 const form={elements:{publisher_id:select},isConnected:true,querySelector(key){
  return key==='[data-portal-ib-output]'?output:invite;
 },querySelectorAll(){return [fetch,approve,reject];}};
 const button=action=>({hidden:action!=='fetch',disabled:false,form,textContent:action,dataset:{fictionalIb:action,publisherId:'A'}});
 const [fetch,approve,reject]=['fetch','approved','rejected'].map(button);
 const scoped=new WeakMap([[form,{}]]);
 const ctx={document:{addEventListener:(type,fn)=>handlersByType.push(fn)},
    portalReviewScope:scoped,fictionalIbReviews:new WeakMap(),directoryReviews:new WeakMap(),
    portalInviteStatus:(out,message)=>{out.textContent=message;},I18n:{text:String},window:{confirm:()=>true},
    api:(path,body)=>{calls.push({path,body});return new Promise((resolve,reject)=>{
      respond={success:caseData=>resolve({json:async()=>({case:caseData})}),reject};
    });}};
 vm.runInNewContext(handlers,ctx);
 const invoke=control=>handlersByType[0]({target:{closest:()=>control}});
 const pending={card_number:'F71',new_date:'2026-12-25',case_id:'fictional',digest:'a'.repeat(64),status:'pending_admin'};
 const stale=invoke(fetch);
 scoped.set(form,{});output.textContent='';
 respond.success(pending);await stale;
 assert.equal(output.textContent,'');
 assert.equal(approve.hidden,true);
 fetch.disabled=false;
 const read=invoke(fetch);respond.success(pending);await read;
 assert.match(output.textContent,/F71/);
 assert.equal(approve.hidden,false);
 const write=invoke(approve);
 assert.equal(approve.hidden,true);
 respond.reject(new Error('uncertain'));await write;
 assert.match(output.textContent,/Hent sagen igen/);
 await invoke(approve);
 assert.equal(calls.length,3);
 assert.equal(invite.textContent,'unchanged');
 const reread=invoke(fetch);respond.success({...pending,status:'approved'});await reread;
 assert.match(output.textContent,/gemt og kvitteret/);
 assert.equal(approve.hidden,true);
});

test('resuming a reviewed group transfer shows controls for the same disabled person only',()=>{
 const begin=app.indexOf('function showPortalGroupIntent(');
 const end=app.indexOf('// This exact refusal',begin);
 assert.ok(begin>=0&&end>begin);
 const controls=new Map(), get=key=>{
  if(!controls.has(key))controls.set(key,{hidden:true,dataset:{},replaceChildren(...children){this.children=children;}});
  return controls.get(key);
 };
 const panel={hidden:true,dataset:{},querySelector:get};
 const form={elements:{publisher_id:{value:'member-A'}},querySelector:()=>panel};
 const ctx={I18n:{text:String},portalGroupMailOptions:new WeakMap(),document:{createElement:()=>({})}};
 vm.runInNewContext(app.slice(begin,end),ctx);
 const resume={group_transfer_resume_target:'Syd',access_stage:'disabled',publisher_id:'member-A',
   group_transfer_mail:{reviewed_address:true,recipients:[]}};
 ctx.showPortalGroupIntent(form,{...resume,publisher_id:'member-B'});
 ctx.showPortalGroupIntent(form,{...resume,access_stage:'enabled'});
 assert.equal(panel.hidden,true);
 ctx.showPortalGroupIntent(form,resume);
 assert.equal(panel.dataset.phase,'resume');
 assert.equal(get('[data-group-intent-review]').hidden,true);
 assert.equal(get('[data-group-transfer-mail]').hidden,false);
 assert.equal(get('[data-group-transfer-mail]').dataset.publisher,'member-A');
 assert.equal(get('[data-group-mail-send]').hidden,true);
 assert.deepEqual(get('[data-group-intent-target]').children.map(option=>option.value),['Syd']);
 assert.match(get('[data-group-intent-hint]').textContent,/adgangen er stadig spærret/);
});

test('changing Portal origin rechecks active status without resending the write',async()=>{
 const calls=[], handlers=[];
 const source=app.slice(app.indexOf('const PORTAL_ORIGIN_NAMES='),app.indexOf('function portalAdminPage()'));
 const result={mode:'local',active:'off',eligible:['off','local'],generation:2};
 let verification='local';
 const env={document:{addEventListener:(name,fn)=>handlers.push(fn),createElement:()=>({})},
  I18n:{text:x=>x,format:(_text,{mode,active})=>`${mode}/${active}`},window:{confirm:()=>true},
  setTimeout:fn=>fn(),api:async(_url,body)=>{
   calls.push(body.action);
   if(body.action==='status'&&verification==='offline')throw Error('offline');
   return {json:async()=>body.action==='configure'?result:{...result,active:verification}};
  }};
 vm.runInNewContext(source,env);
 const start=()=>{
  const select={value:'local',dataset:{generation:'1'},replaceChildren(){}}, save={disabled:false},status={},output={};
  const fields={'#portalOriginMode':select,'[data-portal-origin-action="save"]':save,
   '[data-portal-origin-action="status"]':status,'[data-portal-origin-status]':output};
  const panel={isConnected:true,querySelector:key=>fields[key]};
  const button={dataset:{portalOriginAction:'save'},closest:()=>panel};
  return {select,save,status,output,click:()=>handlers[0]({target:{closest:()=>button}})};
 };
 let view=start();
 await view.click();
 assert.deepEqual(calls,['configure','status']);
 assert.equal(view.output.textContent,'Privat adgang/Privat adgang');
 assert.equal(view.select.dataset.generation,'2');
 verification='offline';calls.length=0;view=start();
 await view.click();
 assert.deepEqual(calls,['configure','status']);
 assert.match(view.output.textContent,/aktiv adgang kunne ikke bekræftes/);
 assert.equal(view.save.disabled,true);
 assert.equal(view.status.disabled,false);
});

test('private origin adoption is reviewed, sent as off, and not offered for public access',async()=>{
 const calls=[],handlers=[],confirmation=[];
 const source=app.slice(app.indexOf('const PORTAL_ORIGIN_NAMES='),app.indexOf('function portalAdminPage()'));
 let permit=false,publicEligible=false;
 const env={document:{addEventListener:(_name,fn)=>handlers.push(fn),createElement:()=>({})},
  I18n:{text:x=>x,format:(_text,{mode,active})=>`${mode}/${active}`},
  window:{confirm:text=>{confirmation.push(text);return permit;}},api:async(_url,body)=>{
   calls.push(JSON.parse(JSON.stringify(body)));
   return {json:async()=>({mode:'off',active:'off',generation:3,eligible:publicEligible?['off','local','public']:['off','local']})};
  }};
 vm.runInNewContext(source,env);
 const select={value:'local',dataset:{},replaceChildren(){}},adoption={hidden:true,disabled:true};
 const status={},fields={'#portalOriginMode':select,'[data-portal-origin-action="save"]':{},
  '[data-portal-origin-action="status"]':status,'[data-portal-origin-action="adopt-local"]':adoption,
  '[data-portal-origin-status]':{}};
 const panel={isConnected:true,querySelector:key=>fields[key]};
 const click=async(action,control)=>handlers[0]({target:{closest:()=>({disabled:control.disabled,
  dataset:{portalOriginAction:action},closest:()=>panel})}});
 await click('status',status);
 assert.equal(adoption.hidden,false);
 await click('adopt-local',adoption);
 assert.equal(calls.length,1);
 assert.match(confirmation.at(-1),/slå adgangen fra nu/);
 permit=true;
 await click('adopt-local',adoption);
 assert.deepEqual(calls.at(-1),{action:'configure',mode:'off',generation:3,adopt_local:true});
 publicEligible=true;
 await click('status',status);
 assert.equal(adoption.hidden,true);
 assert.equal(adoption.disabled,true);
});

require('node:test')('first pairing secrets are blank, local-only and cleared before sending', async () => {
    const calls = [], handlers = [], status = {textContent:''}, confirm = {checked:true};
    const fields = ['version_token','version_setup_key','card_version_token','directory_version_token'];
    const inputs = fields.map((field,i)=>({dataset:{pairingKey:field},value:'abcd'[i].repeat(43)}));
    const peerFields = ['version_token','card_version_token','directory_version_token'];
    const peers = peerFields.map((field,i)=>({dataset:{portalWitnessKey:field},value:'efg'[i].repeat(43)}));
    const include = {checked:false}, pin = {value:''};
    const button={dataset:{pairingKeysAction:'stage_witness'},disabled:false,closest:()=>panel};
    const panel={
        querySelector:s=>s.includes('confirm')?confirm:s.includes('include')?include:s.includes('pin')?pin:status,
        querySelectorAll:s=>s.includes('action')?[button]:s.includes('portal-witness')?peers:inputs
    };
    const env={
        window:{isSecureContext:false,location:{protocol:'http:',hostname:'ha.local'}},
        document:{addEventListener:(type,fn)=>{if(type==='click')handlers.push(fn);}},
        ui:s=>s,I18n:{text:s=>s},saved:()=>{},refresh:async()=>{},
        api:async (url,body)=>{
            assert.ok([...inputs,...peers].every(i=>i.value===''));
            assert.equal(pin.value,'');
            assert.equal(url,'/api/portal/first-pairing');
            calls.push(JSON.parse(JSON.stringify(body)));
            return {json:async()=>({state:body.action==='stage_witness'?'staged':'not_staged'})};
        }
    };
    vm.runInNewContext(app.slice(app.indexOf('function securePortalMailEntry('),app.indexOf('function portalMailSettings(')),env);
    const setup={can_stage_first_pairing_witness:true};
    assert.doesNotMatch(env.portalFirstPairingWitness(setup), /type="password"/);
    await handlers[0]({target:{closest:()=>button}});
    assert.deepEqual(calls,[]);
    env.window={isSecureContext:true,location:{protocol:'http:',hostname:'127.0.0.1'}};
    const mark=env.portalFirstPairingWitness(setup);
    assert.equal((mark.match(/type="password"/g)||[]).length,7);
    assert.doesNotMatch(mark, /\bvalue=|\bname=/);
    confirm.checked=false;
    await handlers[0]({target:{closest:()=>button}});
    assert.deepEqual(calls,[]);
    confirm.checked=true;
    await handlers[0]({target:{closest:()=>button}});
    assert.deepEqual(calls[0],{action:'stage_witness',confirmed:true,...Object.fromEntries(fields.map((f,i)=>[f,'abcd'[i].repeat(43)]))});
    assert.equal(confirm.checked,false);
    assert.doesNotMatch(env.portalFirstPairingWitness({...setup,first_pairing_witness_ready:true}), /type="password"/);
    inputs.forEach((v,i)=>{v.value='abcd'[i].repeat(43);});
    peers.forEach((v,i)=>{v.value='efg'[i].repeat(43);});
    include.checked=confirm.checked=true;
    pin.value='12'.repeat(32);
    await handlers[0]({target:{closest:()=>button}});
    assert.deepEqual(calls[1].portal_review,{portal_pin:'12'.repeat(32),
        tokens:Object.fromEntries(peerFields.map((f,i)=>[f,'efg'[i].repeat(43)]))});
    assert.equal(include.checked,false);
    button.dataset.pairingKeysAction='discard_witness';
    confirm.checked=true;
    await handlers[0]({target:{closest:()=>button}});
    assert.deepEqual(calls[2],{action:'discard_witness',confirmed:true});
});
