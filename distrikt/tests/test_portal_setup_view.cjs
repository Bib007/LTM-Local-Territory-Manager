const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const app = fs.readFileSync(path.join(__dirname, '../app/app.js'), 'utf8');
const renderer = app.slice(app.indexOf('function portalSetupSettings('), app.indexOf('function settingsPage('));
const scope = {ui: value => value, esc: value => value.replaceAll('"', '&quot;').replaceAll('<', '&lt;')};
vm.runInNewContext(renderer, scope);
const show = scope.portalSetupSettings;
assert.equal(show({}), '');
const disabled = show({portal_setup:{state:'disabled'}});
assert.match(disabled, /portalEnableForm/);
assert.doesNotMatch(disabled, /portalAddressForm|portalBrowserOrigin|synkroniseret/);
const setup = show({portal_setup:{state:'setup',origin:'<test"'}});
assert.match(setup, /portalAddressForm/);
assert.match(setup, /&lt;test&quot;/);
assert.doesNotMatch(setup, /portalEnableForm|<test/);
console.log('Portal settings view: hidden, disabled and setup states passed');
