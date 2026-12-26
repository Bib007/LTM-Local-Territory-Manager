import assert from 'node:assert/strict';
import test from 'node:test';
import {mountCongregationStats, readCongregationStats} from '../../portal/frontend/congregation-stats-view.mjs';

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
const period = {start:'2025-09-01',end:'2026-03-01',completions:7,territories:7,
  completed_territories:5,missing:2,assigned:7,home:0,missing_assigned:2,missing_home:0};
const fixture = {statistics_revision:12,as_of:'2026-03-01',
  periods:{service:period,calendar:{...period,start:'2026-01-01'},rolling:{...period,start:'2025-03-01'}},
  territory_totals:{visit_points:126,unknown_visit_cards:3,complete_visit_points:95,temporary_cards:0}};
const walk = root => [root,...root.children.flatMap(walk)];

test('renders whole congregation figures without filters or drill-down in either language',()=>{
  const root = new Element('section');
  const view = mountCongregationStats(root);
  for (const [locale,heading] of [['da','Menighedens statistik'],['en','Congregation statistics']]) {
    view.paint(fixture,locale);
    assert.equal(root.children[0].textContent,heading);
    assert.equal(root.children[1].textContent,locale==='da'
        ?'Antal besøgspunkter mangler for 3 kort. Tallet viser kun kendte besøgspunkter.'
        :'Visit-point counts are missing for 3 cards. Only known visit points are included.');
    assert.deepEqual(walk(root).filter(x=>x.tag==='dd').map(x=>x.textContent),
        [new Intl.NumberFormat(locale,{style:'percent'}).format(.71),'126','7','0','2','0']);
    assert.deepEqual(walk(root).filter(x=>x.tag==='dt').slice(-2).map(x=>x.textContent),
        locale==='da'?['Kort der mangler gennemgang i tjenesteåret','Heraf kort hjemme']
                     :['Cards still due this service year','Of those, cards at home']);
    assert.deepEqual(walk(root).find(x=>x.tag==='meter').attrs.value,'5');
    assert.deepEqual(walk(root).find(x=>x.tag==='meter').attrs.max,'7');
    assert.ok(!walk(root).some(x=>['a','button','input','select','form'].includes(x.tag)));
  }
  view.paint({...fixture,territory_totals:{...fixture.territory_totals,unknown_visit_cards:0}},'en');
  assert.equal(root.children[1].textContent,'');
  view.clear();
  assert.ok(root.hidden);
  assert.equal(walk(root).filter(x=>x.tag==='dd').length,0);
});

test('rejects group breakdowns and removes stale figures instead of showing invented zeros',()=>{
  const root = new Element('section'), view = mountCongregationStats(root);
  for (const data of [null,{...fixture,groups:[{name:'Private group'}]},
                      {...fixture,territory_totals:{...fixture.territory_totals,visit_points:-1}},
                      {...fixture,periods:{...fixture.periods,service:{...period,completed_territories:8}}}]) {
    view.paint(fixture,'en');
    view.paint(data,'en');
    assert.equal(walk(root).filter(x=>x.tag==='dd'||x.tag==='meter').length,0);
    assert.equal(root.children[1].textContent,'Congregation statistics are unavailable.');
  }
});

test('absent denominator is not zero coverage and known visit points are not visits',()=>{
  const empty = {...period,completions:0,territories:0,completed_territories:0,missing:0,
    assigned:0,missing_assigned:0};
  assert.deepEqual(readCongregationStats({...fixture,periods:{...fixture.periods,service:empty}}),
    {coveragePercent:null,serviceStart:empty.start,serviceEnd:empty.end,serviceCompleted:0,serviceTotal:0,visits:126,unknownVisitCards:3,completions:0,stock:0,outstanding:0,outstandingHome:0});
  assert.equal(readCongregationStats({...fixture,projection_version:'1.0.0'}),null);
  assert.equal(readCongregationStats({...fixture,periods:{...fixture.periods,service:{...period,start:'2025-02-30'}}}),null);
});
