const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const app = fs.readFileSync(path.join(__dirname, '../app/app.js'), 'utf8');
let calls = 0;
let outcome = {};
const scope = {
    state: {loans: []},
    ui: s => s, esc: s => s,
    I18n: {text: s => s},
    document: {addEventListener() {}},
    api: async (...args) => {
        assert.deepEqual(args, ['/api/state']); // GET only, never a mutating body.
        calls++;
        if (outcome instanceof Error) throw outcome;
        return {json: async () => outcome};
    }
};
vm.runInNewContext(app.slice(app.indexOf('function portalReconciliationText('),
    app.indexOf('function quickLoanAction(')), scope);
const card = {id:'fictional', haos_paper_blocked:true};
const texts = c => scope.portalReconciliationText(c,scope.state);
assert.equal(scope.portalReconciliation({id:'unheld'}),'');
assert.match(texts({...card,haos_portal_publication:'unconfirmed'}), /allerede være modtaget/);
assert.match(texts({...card,haos_portal_progress:{state:'retained'}}), /stadig beholdt digitalt/);
assert.match(texts({...card,haos_portal_progress:{state:'returned'}}), /ikke en frigivelse/);
assert.match(texts({...card,haos_portal_progress_unverified:true}), /læse den gemte Portal-kvittering sikkert/);
assert.match(texts({...card,in_folder:true}), /Afstem den fysiske placering/);
scope.state.loans = [{card_id:card.id,returned:false}];
assert.match(texts(card), /Afstem den fysiske placering/);
assert.match(scope.portalReconciliation(card), /type="button"/);
const content = {innerHTML:'',replaceChildren(){this.innerHTML='';}};
const status = {textContent:''};
const panel = {isConnected:true,querySelector:s=>s.endsWith('-body]')?content:status};
const button = {disabled:false,closest:()=>panel,dataset:{portalReconciliationRead:card.id}};
(async () => {
    outcome = {cards:[{...card,haos_portal_progress:{state:'returned'}}],loans:[]};
    const read=scope.readPortalReconciliation(button);
    await scope.readPortalReconciliation(button);
    await read;
    assert.equal(calls,1);
    assert.match(content.innerHTML, /Afleveringen er bekræftet/);
    assert.match(status.textContent, /fortsat aktiv/);
    assert.equal(button.disabled,false);
    outcome = new Error('private internal state');
    await scope.readPortalReconciliation(button);
    assert.equal(calls,2);
    assert.match(status.textContent, /kunne ikke bekræftes/);
    assert.doesNotMatch(status.textContent,/private internal state/);
    outcome = {cards:[],loans:[]};
    await scope.readPortalReconciliation(button);
    assert.equal(content.innerHTML,'');
    assert.match(status.textContent,/vises ikke længere/);
})().catch(error=>{console.error(error);process.exitCode=1;});
