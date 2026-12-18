import assert from 'node:assert/strict';
import test from 'node:test';
import {mountCongregationStats} from '../../portal/frontend/congregation-stats-view.mjs';

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attrs = {};
    this.classList = {add() {}};
    this.ownerDocument = {createElement: tag => new Element(tag)};
    this.textContent = '';
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
}
const fixture = {coveragePercent:71,visits:126,queued:0,stock:null};
const walk = root => [root,...root.children.flatMap(walk)];

test('renders whole congregation figures without filters or drill-down in either language',()=>{
  const root = new Element('section');
  const view = mountCongregationStats(root);
  for (const [locale,heading] of [['da','Menighedens statistik'],['en','Congregation statistics']]) {
    view.paint(fixture,locale);
    assert.equal(root.children[0].textContent,heading);
    assert.deepEqual(walk(root).filter(x=>x.tag==='dd').map(x=>x.textContent),
        [new Intl.NumberFormat(locale,{style:'percent'}).format(.71),'126','0']);
    assert.ok(!walk(root).some(x=>['a','button','input','select','form'].includes(x.tag)));
  }
  view.clear();
  assert.ok(root.hidden);
  assert.equal(walk(root).filter(x=>x.tag==='dd').length,0);
});

test('rejects group breakdowns and removes stale figures instead of showing invented zeros',()=>{
  const root = new Element('section'), view = mountCongregationStats(root);
  for (const data of [null,{...fixture,groups:[{name:'Private group'}]},
                      {...fixture,stock:-1},{...fixture,coveragePercent:101}]) {
    view.paint(fixture,'en');
    view.paint(data,'en');
    assert.equal(walk(root).filter(x=>x.tag==='dd').length,0);
    assert.equal(root.children[1].textContent,'Congregation statistics are unavailable.');
  }
});
