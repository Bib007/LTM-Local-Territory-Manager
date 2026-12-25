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
    app.indexOf("document.addEventListener('click',event=>{\n const button=event.target.closest?.('[data-portal-connection-test]');")), scope);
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
    assert.match(output.textContent,/Synkronisering er ikke aktiveret/);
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
    assert.equal(output.textContent,'Portalens lokale forbindelse svarer ikke. Prøv igen senere.');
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
for(const [last_probe,copy] of [['verified','Seneste test bekræftede forbindelsen.'],
    ['unverified','Forbindelsen kunne ikke bekræftes ved seneste test.'],
    ['unreachable','Portal svarede ikke ved seneste test.'],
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
