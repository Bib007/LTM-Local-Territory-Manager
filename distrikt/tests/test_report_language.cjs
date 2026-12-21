// Synthetic report periods, current/archived coverage and original print contracts.
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'../app',name),'utf8'),nodes=new Map(),listeners={},writes=[];
const get=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',dataset:{},style:{},open:false,addEventListener(){},showModal(){this.open=true;}});return nodes.get(id);};
class Fields{constructor(form){this.values=new Map(form.fields);}has(k){return this.values.has(k);}[Symbol.iterator](){return this.values[Symbol.iterator]();}}
const c={console,Date,Intl,Number,String,Math,Map,Set,Array,Object,JSON,Promise,FormData:Fields,writes,location:{origin:'http://127.0.0.1:9999'},
 setTimeout(){},clearTimeout(){},frontResizeObserver:null,DistrictMap:{dispose(){}},window:{addEventListener(){}},
 document:{getElementById:get,querySelector(){return {content:'INVENTED_TOKEN'};},addEventListener(k,fn){(listeners[k]??=[]).push(fn);}},fetch(){throw Error('Network forbidden');}};
vm.createContext(c);for(const name of ['i18n.js','workspace.js','ktm-report-ui.js','report-map.js','s13-template.js','report-print.js'])vm.runInContext(read(name),c);
const source=read('app.js');vm.runInContext(source.slice(0,source.indexOf('(async()=>{try{await refresh();')),c);
const run=s=>vm.runInContext(s,c);
run(`GeoUI={data:{main_boundary:{points:[]}}};state={boundary_report:{visits:91,ib:7,ib_total:11},today:'2026-10-16',settings:{congregation:'Tjenesteår <invented> & Kort'},
 cards:[{id:'c1',number:'101',name:'Fiktiv',area_id:'a',addresses:[{count:6}],geo_polygon:[]},{id:'c2',number:'102',area_id:'',addresses:[{count:4}],geo_polygon:[],temporary:true}],
 archived_cards:[{id:'archived',number:'99',addresses:[{count:9}],archived:true}],areas:[{id:'a',name:'Kort <invented>'}],publishers:[{id:'p',name:'Forkynder <invented>'}],
 loans:[{id:'l',card_id:'c1',publisher_id:'p',assigned:'2026-09-01',cycle_start:'2026-09-01',returned:null}],
 completions:[{id:'e1',card_id:'c1',date:'2026-09-01',visits:5},{id:'e2',card_id:'c1',date:'2026-09-15',visits:6},{id:'e3',card_id:'archived',date:'2026-10-01',visits:9},{id:'e4',card_id:'c2',date:'2025-10-15',visits:4},{id:'e5',card_id:'c2',date:'2025-10-16',visits:4}],
 visits:[{id:'v',date:'2026-09-10',note:'KTM-besøg <invented> & Kort'},{id:'v-old',date:'2025-09-01',note:'OLD'}],
 ib:[{card_id:'c1',road:'DO_NOT_INCLUDE_ROAD',number:'PRIVATE_NO'}]};year=2027;
 mutate=async(action,data,options)=>writes.push({action,data,options});`);
run('state.report_summary={territory_totals:{visit_points:10,unknown_visit_cards:0,ib_total:11}}');
const original=run('JSON.stringify(state)'),print={},contracts={},submit=listeners.submit.find(fn=>String(fn).includes("case 'visitForm'"));
const counts=markup=>Array.from(markup.matchAll(/<td>(\d+)<\/td>/g),m=>Number(m[1]));
const formContract=markup=>(markup.match(/(?:name|value|type|max|maxlength|data-action|data-id|data-value)="[^"]*"/g)||[]).join('\n');
(async()=>{
 const submitted={};
 for(const language of ['da','en']){
  run(`I18n.set('${language}');Workspace.reportPeriod='service'`);print[language]=run("reportPrintDocument({calendar:'<div>FIXED_CALENDAR_MAP</div>',service:'<div>FIXED_SERVICE_MAP</div>',rolling:'<div>FIXED_ROLLING_MAP</div>'},'all')");
  assert.equal(run('Workspace.reportPeriod'),'service');assert.match(print[language],/<html lang="da">/);assert.match(print[language],/margin:15mm/);assert.match(print[language],language==='en'?/s13-background-en.jpg/:/s13-background.jpg/);if(language==='da')assert.match(print[language],/Hus til hus/);else assert.doesNotMatch(print[language],/Hus til hus/);
  assert.match(print[language],/<section class="reportCover"[^>]*>[\s\S]*?<h1>Tjenesteår &lt;invented&gt; &amp; Kort<\/h1>/);
  assert.match(print[language],language==='en'?/Report prepared on/:/Rapport udarbejdet den/);
  assert.equal((print[language].match(/class="reportCoverLogo" src="[^"]*\/brand-logo-light\.svg"/g)||[]).length,1);
  assert.equal((print[language].match(/class="reportRing"/g)||[]).length,3);
   assert.equal((print[language].match(/class="report s13Original s13Period"/g)||[]).length,2,'Non-service periods use the original S-13 form with a period banner');
   assert.equal((print[language].match(/class="report s13Original(?: s13Period)?"/g)||[]).length,3,'Original S-13 appears for all three periods');
  const boundary=run('Workspace.boundaryReport()');
  const points=language==='en'?/Visit points on current territory cards/:/Besøgspunkter på aktuelle distriktskort/;
  const allIB=language==='en'?/Do-not-call records in total/:/IB-registreringer i alt/;
  const oldMapped=language==='en'?/Of which mapped inside the boundary/:/Heraf kortlagt inden for grænsen/;
  for(const html of [boundary,print[language]]){
    assert.match(html,points);assert.match(html,allIB);
    assert.doesNotMatch(html,/Besøgstallet er summen|IB-tallet omfatter alle aktive|The visit-point total uses|Do-not-call total includes all active/);
    assert.doesNotMatch(html,oldMapped);
    assert.match(html,/<strong>10<\/strong>/);assert.match(html,/<strong>11<\/strong>/);
    assert.doesNotMatch(html,/<strong>91<\/strong>|<strong>7<\/strong>/);
  }
  const noIB=run('(()=>{const d=state.report_summary.territory_totals;state.report_summary.territory_totals={visit_points:10,unknown_visit_cards:2};const h=Workspace.boundaryReport();state.report_summary.territory_totals=d;return h;})()');
  assert.match(noIB,points);assert.doesNotMatch(noIB,allIB);
  assert.match(noIB,language==='en'?/Cards without a known visit count/:/Kort uden et kendt besøgstal/);
  const mapPages=Array.from(print[language].matchAll(/<section class="report reportMapPage[^"]*">([\s\S]*?)<\/section>/g),m=>m[1]);
  assert.equal(mapPages.length,3);assert.match(mapPages[0],/Kalenderår 2026/);assert.match(mapPages[0],/FIXED_CALENDAR_MAP/);assert.match(mapPages[1],/Tjenesteår 2026\/2027/);assert.match(mapPages[1],/FIXED_SERVICE_MAP/);assert.match(mapPages[2],/Seneste 12 måneder/);assert.match(mapPages[2],/FIXED_ROLLING_MAP/);assert.doesNotMatch(print[language],/data-ui|Kort til opfølgning|AKTUEL OPFØLGNING/);
  // Deliberate print choice: never include unrelated period pages.
   for(const chosen of ['calendar','service','rolling']){
    const single=run(`reportPrintDocument({calendar:'<div>FIXED_CALENDAR_MAP</div>',service:'<div>FIXED_SERVICE_MAP</div>',rolling:'<div>FIXED_ROLLING_MAP</div>'},'${chosen}')`);
    assert.equal((single.match(/class="report reportMapPage/g)||[]).length,1,chosen);
    assert.equal((single.match(/class="reportchart"/g)||[]).length,1,chosen);
    assert.match(single,/Gennemgange pr. måned/);assert.match(single,/Sidste KTM besøg/);
    for(const name of ['calendar','service','rolling'])assert.equal(single.includes('FIXED_'+name.toUpperCase()+'_MAP'),name===chosen,chosen+' must not contain '+name);
    assert(single.includes('s13-background'),'The original S-13 background is used for every period');
     assert.equal((single.match(/class="report s13Original s13Period"/g)||[]).length,chosen==='service'?0:1,'Other periods use the original S-13 with a period banner');
     assert.equal((single.match(/class="report s13Original(?: s13Period)?"/g)||[]).length,1);
     if(chosen!=='service'){
      const expected=chosen==='calendar'?'2026-01-01':'2025-10-16';
      assert.match(single,new RegExp(expected.slice(0,4)),'Extract displays its selected period');
      assert.match(single,language==='en'?/Original S-13 layout with selected-period data/:/S-13-formular med periodedata/);
      assert.match(single,/<image href="[^"]*s13-background(?:-en)?\.jpg"/);assert.doesNotMatch(single,/<table[^>]*class="[^"]*s13/, 'No replacement S-13 table');
     }
    assert.equal(run('Workspace.reportPeriod'),'service','Print restores the selected screen period');
   }
   for(const mode of ['calendar','service','rolling']){
     const standalone=run(`reportPrintDocument({},'${mode}',{s13Only:true})`);
     assert.doesNotMatch(standalone,/class="report reportMapPage|class="reportchart"/,'Standalone print must contain only S-13 pages');
     assert.equal((standalone.match(/class="report s13Original(?: s13Period)?"/g)||[]).length,1);
     assert.equal((standalone.match(/class="report s13Original s13Period"/g)||[]).length,mode==='service'?0:1);
    }
    assert.throws(()=>run("reportPrintDocument(null,'invalid')"),/Ugyldigt rapportperiodevalg/);
   const summary=run("Workspace.reportSummary('service',true,true)");assert.match(summary,/Tjenesteår &lt;invented&gt; &amp; Kort/);assert.match(summary,/<strong>3<\/strong>/);assert.doesNotMatch(summary,/Anslåede besøg|Estimated visits/);assert.match(summary,/>50%<\/text>/);
  const beforeOverview=run('Workspace.reportPeriod'),overview=run('Workspace.reportOverview(true)');
  assert.equal(run('Workspace.reportPeriod'),beforeOverview,'Comparing periods must not change map selection');
  assert.match(overview,language==='en'?/Combined report overview/:/Samlet rapportoversigt/);
  const figures=Array.from(overview.matchAll(/<article class="reportPeriod" data-report-period="([^"]+)">([\s\S]*?)<\/article>/g));
  assert.deepEqual(figures.map(f=>f[1]),['calendar','service','rolling']);
  assert.deepEqual(Array.from(figures[0][2].matchAll(/<strong>([^<]+)<\/strong>/g),m=>m[1]),['1','1','3','2','1']);
  assert.deepEqual(Array.from(figures[1][2].matchAll(/<strong>([^<]+)<\/strong>/g),m=>m[1]),['1','1','3','2','1']);
  assert.deepEqual(Array.from(figures[2][2].matchAll(/<strong>([^<]+)<\/strong>/g),m=>m[1]),['2','0','4','2','0']);
  assert.doesNotMatch(overview,/DO_NOT_INCLUDE_ROAD|PRIVATE_NO|reportDistrictMap|<invented>/);
  assert.equal((print[language].match(/class="reportchart"/g)||[]).length,3,'All three periods intentionally include their own month timelines');
  assert.equal((print[language].match(/data-report-period=/g)||[]).length,0,'No combined overview is included in the period PDFs');
  assert(print[language].indexOf('reportchart')<print[language].indexOf('<section class="report reportMapPage'));assert.match(print[language],/Sidste KTM besøg/);
  assert.match(summary,language==='en'?/>Current territories completed<\//:/>Gennemgåede aktuelle distrikter<\//);
   assert.match(summary,language==='en'?/Territory cards not completed in the period/:/Ikke gennemgåede distriktskort i perioden/);
   assert.match(summary,/\b102\b/);assert.doesNotMatch(summary,/Sidste dato kan ligge|Last date may be outside/);
  const service=counts(run("Workspace.reportChart('2026-09-01','2027-08-31')"));assert.equal(service.length,12);assert.equal(service.reduce((a,b)=>a+b,0),3);assert.equal(service[0],2);assert.equal(service[1],1);
  const current=counts(run('Workspace.reportChart(...Workspace.periodBounds("service"))'));assert.equal(current.length,2,'The current service-year report stops at today');assert.equal(current.reduce((a,b)=>a+b,0),3);
  const rolling=run("Workspace.periodBounds('rolling')");assert.equal(rolling[0],'2025-10-16');assert.equal(rolling[1],'2026-10-16');const monthly=counts(run('Workspace.reportChart(...Workspace.periodBounds("rolling"))'));assert.equal(monthly.length,13);assert.equal(monthly.reduce((a,b)=>a+b,0),4);
  for(const [tab,mode] of [['Kalender','calendar'],['Rapport','service'],['Rullende','rolling']]){
   run(`reportTab='Rapport';Workspace.reportPeriod='${mode}';Workspace.reportPreview=true`);
   const screen=run('Workspace.reports()');
   assert.equal(run('Workspace.reportPeriod'),mode);
   assert.equal((screen.match(/class="metrics"/g)||[]).length,2);
   assert.match(screen,points);assert.match(screen,allIB);assert.doesNotMatch(screen,oldMapped);
   assert.equal((screen.match(/class="reportRing"/g)||[]).length,1);
   assert.doesNotMatch(screen,/class="reportComparison"/);
   assert.equal(screen.includes('id="calendarYear"'),mode==='calendar');
   assert.equal(screen.includes('class="report s13Original"'),mode==='service');
   assert.equal(screen.includes('class="report s13Original s13Period"'),mode!=='service');
   assert.match(screen,mode==='service'?/Hent original udfyldt S-13|Download filled S-13/:/Print S-13-formular for perioden|Print S-13 form for selected period/);assert.match(screen,/id="reportPrintPeriod"/);assert.match(screen,new RegExp('value="'+mode+'" selected'));
  }
  run("reportTab='Rapport';Workspace.reportPeriod='rolling'");const screen=run('Workspace.reports()');assert.doesNotMatch(screen,/Kort til opfølgning|AKTUEL OPFØLGNING/);assert.match(screen,language==='en'?/s13-background-en\.jpg/:/s13-background\.jpg/,'The S-13 appendix uses the original background for the selected language');assert.doesNotMatch(screen,/Estimated visits|Anslåede besøg/);assert.match(screen,/<strong>4<\/strong>/);assert.doesNotMatch(screen,/>The original S-13 is included as an appendix\.</);
  run("reportTab='Besøg'");const visits=run('Workspace.reports()');assert.match(visits,/KTM-besøg &lt;invented&gt; &amp; Kort/);assert.match(visits,/data-id="v"/);assert.match(visits,/OLD/,'Historic remarks remain visible in the visit list');contracts[language]=[formContract(visits)];
  assert.equal(run("ktmTuesday('2026-09-08')"),true);
  assert.equal(run("ktmTuesday('2026-09-11')"),false);
  assert.equal(run("latestKtmTuesday('2026-10-16')"),'2026-10-13');
  run("editVisit()");assert.match(get('dialog').innerHTML,/value="2026-10-13"/,'New visits default to the current week Tuesday');
  run("editVisit('v')");assert.equal(get('dialog').lang,language);
  const visitForm=get('dialog').innerHTML;
  assert.match(visitForm,/value="2026-09-10"/,'Historic non-Tuesday dates remain visible without migration');
  assert.match(visitForm,/id="ktmVisitDate"[^>]*aria-describedby="ktmTuesdayHint ktmDateStatus"/);
  assert.match(visitForm,language==='en'?/Select the Tuesday of the CO visit week/:/Vælg tirsdagen i KTM-ugen/);
  assert.doesNotMatch(visitForm,/name="note"|KTM-besøg &lt;invented&gt; &amp; Kort/,'Existing remarks are not editable from the date dialog');
  contracts[language].push(formContract(visitForm));
  const fields=[['date','2026-09-08']];await submit({target:{id:'visitForm',dataset:{id:'v'},fields,reportValidity(){return true;},querySelector(){return {disabled:false};}},preventDefault(){}});submitted[language]=JSON.parse(JSON.stringify(writes.at(-1)));
  assert.equal('note' in submitted[language].data,false,'Omitted remarks are preserved by the server');
  assert.equal(submitted[language].data.scheduled,false);
  await submit({target:{id:'visitForm',dataset:{},fields:[['date','2026-10-20']],reportValidity(){return true;},querySelector(){return {disabled:false};}},preventDefault(){}});
  assert.equal(writes.at(-1).data.scheduled,true);
  run("state.visits.push({id:'extra',date:'2026-09-22'},{id:'planned',date:'2026-10-20',scheduled:true})");
  const chart=run("Workspace.dashboardChart('2026-09-01','2027-08-31')");
  assert.equal((chart.match(/data-ktm-marker="previous"/g)||[]).length,2);
  assert.equal((chart.match(/data-ktm-marker="scheduled"/g)||[]).length,1);
  assert.match(chart,language==='en'?/Next CO visit/:/Næste KTM-besøg/);
  const report=run("Workspace.reportChart('2026-09-01','2026-10-31')");
  assert.match(report,/data-ktm-marker="scheduled"/);
  assert.match(chart,language==='en'?/Previous CO visit/:/Forrige KTM-besøg/);
  run("state.today='2026-10-21'");
  const nextDay=run("Workspace.reportChart('2026-09-01','2026-10-31')");
  assert.equal((nextDay.match(/data-ktm-marker="previous"/g)||[]).length,3);
  assert.doesNotMatch(nextDay,/data-ktm-marker="scheduled"/);
  run("state.today='2026-10-16'");
  assert.equal((report.match(/data-ktm-marker="previous"/g)||[]).length,2);
  const partial=run("Workspace.reportChart('2026-09-11','2026-10-19')");
  assert.equal((partial.match(/data-ktm-marker=\"previous\"/g)||[]).length,1);
  assert.doesNotMatch(partial,/data-ktm-marker=\"scheduled\"/);
  run('state.visits.splice(-2)');
  const details=run('reportDetails(true)');assert.doesNotMatch(details,/DO_NOT_INCLUDE_ROAD|PRIVATE_NO|Midlertidige kort|Temporary cards/);assert.doesNotMatch(details,/Forkynder|publisher|Anslåede|Estimated|IB-registreringer/);assert.match(details,/class="tablewrap"/);
  assert.equal(run('JSON.stringify(state)'),original);
 }
 // Empty periods still show a timeline and zero totals without a fabricated visit.
 c.emptyStateFixture=run('JSON.stringify(state)');run('state.completions=[];state.visits=[]');
 for(const chosen of ['calendar','service','rolling','all']){
  const emptyPdf=run(`reportPrintDocument({},'${chosen}')`);
  assert.match(emptyPdf,/Gennemgange pr. måned/);assert.doesNotMatch(emptyPdf,/Sidste KTM besøg/);
  assert.equal((emptyPdf.match(/class="reportchart"/g)||[]).length,chosen==='all'?3:1);
  assert.doesNotMatch(emptyPdf,/NaN|Infinity|undefined/);
 }
 run('state=JSON.parse(emptyStateFixture)');
 const unchangedPrintSections=html=>html.split('<div class="printReports">')[1].replace(/<section class="(?:report (?:s13Original(?: s13Period)?|boundaryReport)|reportCover)"[\s\S]*?<\/section>/g,'');assert.equal(unchangedPrintSections(print.en),unchangedPrintSections(print.da),'Language switching preserves all other printed report data; original S-13 follows the chosen language');assert.match(print.en,/>Print \/ save PDF<\//);assert.match(print.da,/>Udskriv \/ gem PDF<\//);assert.deepEqual(contracts.en,contracts.da);assert.deepEqual(submitted.en.data,submitted.da.data);assert.equal(submitted.en.action,'visit.save');
 assert.deepEqual(Array.from(run("Workspace.periodBounds('calendar')")),['2026-01-01','2026-10-16']);
 run('Workspace.calendarYear=2025');assert.deepEqual(Array.from(run("Workspace.periodBounds('calendar')")),['2025-01-01','2025-12-31']);
 assert.equal(run('Workspace.reportInventory(...Workspace.periodBounds("calendar")).events'),2);

 const olderCalendar=JSON.parse(run('JSON.stringify(allocationRows(...Workspace.periodBounds("calendar")))'));
 const priorCompleted=olderCalendar.find(r=>r.number==='102');
 assert(priorCompleted.allocations.some(a=>a.completed==='2025-10-16'),'Calendar-year S-13 extract uses the selected historical year');
 assert(priorCompleted.allocations.some(a=>a.completed==='2025-10-15'),'A previous calendar year contains all its genuine dated completions');
 const currentCalendar=JSON.parse(run('JSON.stringify(allocationRows(...Workspace.periodBounds("rolling")))'));
 assert(currentCalendar.find(r=>r.number==='102').allocations.some(a=>a.completed==='2025-10-16'),'Rolling period includes its exact start date');
 assert(!currentCalendar.find(r=>r.number==='102').allocations.some(a=>a.completed==='2025-10-15'),'Rolling period excludes the preceding day');
 const beforeReference=run('JSON.stringify(allocationRows("2026-09-01","2027-08-31").find(r=>r.number==="101"))');
 const beforeLoanLine=run('Workspace.loanLine(state.loans[0])');
 run('state.completions.push({card_id:"archived",loan_id:"l",date:"2026-10-02"})');
 assert.equal(run('JSON.stringify(allocationRows("2026-09-01","2027-08-31").find(r=>r.number==="101"))'),beforeReference);
 const archivedRows=JSON.parse(run('JSON.stringify(allocationRows("2026-09-01","2027-08-31").find(r=>r.number==="99").allocations)'));
 assert.deepEqual(archivedRows.at(-1),{person:'',assigned:null,completed:'2026-10-02'},'A completion on an archived card cannot inherit another card’s publisher');
 assert.equal(run('Workspace.loanLine(state.loans[0])'),beforeLoanLine);
 run('state.completions.pop()');

 run('Workspace.calendarYear=null');
 const savedForDates=run('JSON.stringify(state)');
 run("state.cards[1].last_completed='2026-01-01';state.completions.push({id:'boundary',card_id:'c1',date:'2026-01-01'},{id:'excluded',card_id:'c1',date:'2025-12-31'},{id:'future',card_id:'c2',date:'2026-10-17'})");
 assert.equal(run('Workspace.reportInventory(...Workspace.periodBounds("calendar")).events'),4,'Calendar boundaries exclude yesterday-year and tomorrow');
 assert.equal(run('Workspace.reportInventory(...Workspace.periodBounds("calendar")).covered'),2,'Known completion date counts even without a matching retained event');
 assert.equal(run('Workspace.reportInventory(...Workspace.periodBounds("calendar")).missing'),0);
 run("state.cards[1].last_completed=null;state.completions=state.completions.filter(e=>e.card_id!=='c1')");
 assert.equal(run('Workspace.reportInventory(...Workspace.periodBounds("calendar")).missingAssigned'),1,'An assigned district with no recorded completion remains visible in aggregate');
 c.restoreState=JSON.parse(savedForDates);run('state=restoreState');
 // #33: real completion days, not the day of registration or the latest cache.
 const saved33=run('JSON.stringify(state)');
 run(`state.cards=[
  {id:'early',number:'F-33A',last_completed:'2026-10-12'},
  {id:'late',number:'F-33B',last_completed:'2026-09-10'},
  {id:'unknown',number:'F-33C',last_completed:'2026-02-30'},
  {id:'home',number:'F-33D'},
  {id:'prior',number:'F-33E',last_completed:'2026-10-15'},
  {id:'boundary',number:'F-33F'},
  {id:'outside',number:'F-33G'}
 ];state.loans=[
  {card_id:'late',assigned:'2026-08-01',cycle_start:'2026-09-20',returned:null},
  {card_id:'unknown',assigned:null,cycle_start:'2026-10-01',returned:null},
  {card_id:'home',assigned:'2026-08-01',returned:'2026-09-01'}
 ];state.completions=[
  {card_id:'early',date:'2026-10-12'},
  {card_id:'early',date:'2025-12-31',created:'2026-10-16'},
  {card_id:'late',date:'2026-09-10'},
  {card_id:'late',date:'2026-09-12',created:'2026-10-16'},
  {card_id:'unknown',date:'2026-02-30'},
  {card_id:'unknown',date:null},
  {card_id:'home',date:'2026-10-17'},
  {card_id:'prior',date:'2026-10-15',previous_completed:'2025-10-16'},
  {card_id:'boundary',date:'2026-10-16'},
  {card_id:'outside',date:'2025-10-15'}
 ];Workspace.calendarYear=2025;I18n.set('da');`);
 const historic33=run('Workspace.reportInventory(...Workspace.periodBounds("calendar"))');
 assert.equal(historic33.events,2,'Retained previous dates count toward coverage, not fabricated events');
 assert.deepEqual(Array.from(historic33.missingCards,c=>c.id),['late','unknown','home','boundary']);
 assert.equal(historic33.lastCompleted.get('late'),'2026-09-12','Latest date derives from actual recorded events, not stale card cache');
 const rolling33=run('Workspace.reportInventory(...Workspace.periodBounds("rolling"))');
 assert(rolling33.completedIds.has('prior'),'Known retained start-boundary date remains evidence');
 assert(!rolling33.completedIds.has('outside'),'Day before rolling start is excluded');
 const service33=run('Workspace.reportInventory(...Workspace.periodBounds("service"))');
 assert(service33.completedIds.has('boundary'),'Today is inclusive');
 assert(!service33.completedIds.has('home'),'Future completion does not remove the card');
 assert(!service33.completedIds.has('unknown'),'Invalid or missing date does not remove the card');
 assert.equal(run('state.today'),'2026-10-16');
 assert.equal((Date.parse('2026-10-16')-Date.parse('2026-08-01'))/86400000,76,'Physical assignment age, not cycle start or completion date');
 const check33=run('JSON.stringify(state)');
 for(const markup of [run("Workspace.reportSummary('calendar',false,true)"),run("Workspace.reportSummary('calendar',false,false)")]){
  const row=number=>{const value=Array.from(markup.matchAll(/<tr>([\s\S]*?)<\/tr>/g),m=>m[1]).find(r=>r.includes('<td>'+number+'</td>'));assert(value,'Missing row '+number);return value.replace(/<[^>]*>/g,'');};
  assert.match(row('F-33B'),/12\.9\.2026[\s\S]*?Udleveret nu · 1\.8\.2026 · 76 dage i alt/);
  assert.match(row('F-33C'),/Ingen dato registreret[\s\S]*?Udleveret nu · Ingen dato registreret/);
  assert.match(row('F-33D'),/Hjemme nu/);
  assert.doesNotMatch(markup,/F-33A|F-33E|F-33G|NaN|Invalid Date/);
 }
 run("I18n.set('en')");assert.match(run("KtmReportUI.missing('calendar',true)"),/76 days in total/);
 run("state.profile={permissions:['cards.view','history.view']}");
 assert.doesNotMatch(run("KtmReportUI.missing('calendar',false)"),/76 dage|Udleveret nu|Hjemme nu/);
 assert.doesNotMatch(run("KtmReportUI.missing('calendar',true)"),/76 days|Currently assigned|Currently available/);
 run('delete state.profile');assert.equal(run('JSON.stringify(state)'),check33,'Reports never modify recorded data');
 c.restore33=JSON.parse(saved33);run('state=restore33;Workspace.calendarYear=null');

 run('year=2026');const historical=run('Workspace.reportOverview(true)');assert.match(historical,/2025\/2026/);assert.match(historical,/2025-10-16|16\.10\.2025/);run('year=2027');
 run("state.today='2024-02-29'");assert.equal(run("Workspace.periodBounds('rolling')[0]"),'2023-02-28');assert.equal(counts(run("Workspace.reportChart('2023-02-28','2024-02-29')")).length,13);
 // Opdigtede høje/brede grænser: hele grænsen påvirker formatet, også uden kort.
 const geometry=run('JSON.stringify(state.cards)');
 const checkPrintCrop=()=>{
  const {crop,size,frame,points}=run(`(()=>{
   const size={x:1000,y:800};
   const map={latLngToContainerPoint:([lat,lng])=>({x:100+(lng-10)*4000,y:720-(lat-55)*5000})};
   const points=ReportMap.points().map(([lng,lat])=>map.latLngToContainerPoint([lat,lng]));
   const frame=ReportMap.printFrame();
   return {crop:ReportMap.printCrop(map,size,frame),size,frame,points};
  })()`);
  assert(crop.width<=size.x&&crop.height<=size.y,'The crop stays inside loaded tiles');
  assert(Math.abs(crop.width/crop.height-frame.width/frame.height)<.01,'The crop matches the target PDF orientation');
  for(const {x,y} of points)assert(x>crop.x&&y>crop.y&&x<crop.x+crop.width&&y<crop.y+crop.height,'The whole district remains inside the crop');
 };
 run('GeoUI.data.main_boundary={points:[[10,55],[10.01,55],[10.01,55.12],[10,55.12]]}');
 assert(run('ReportMap.aspectRatio()')<1,'A north/south boundary needs a portrait viewport');
 assert.match(run('ReportMap.html()'),/aspect-ratio:0\.6000/);
 checkPrintCrop();
 run('GeoUI.data.main_boundary={points:[[10,55],[10.2,55],[10.2,55.01],[10,55.01]]}');
 assert(run('ReportMap.aspectRatio()')>2,'An east/west boundary needs a landscape viewport');
 checkPrintCrop();
 run('GeoUI.data.main_boundary={points:[]};state.cards[0].geo_polygon=[[10,55],[10.02,55],[10.02,55.08],[10,55.08]]');
 assert(run('ReportMap.aspectRatio()')<1,'Card boundaries work without an outer boundary');
 run('state.cards[0].geo_polygon=[[10,55],[10,55],[10,55]]');assert(Number.isFinite(run('ReportMap.aspectRatio()')));
 run('state.cards[0].geo_polygon=[]');assert.equal(run('ReportMap.aspectRatio()'),1.4);
 assert.equal(run('JSON.stringify(state.cards)'),geometry);
 const reportLanguage=run('I18n.language()');
 run("I18n.set('en')");
 assert.match(await run('ReportMap.printable()'),/No territory cards have a geographical boundary yet/);
 run('GeoUI.data.main_boundary={points:[[10,55],[10.2,55],[10.2,55.01],[10,55.01]]}');
 assert.match(await run('ReportMap.printable({withoutBackground:true})'),/aria-label="Territory boundaries without a basemap"/);
 run(`I18n.set('${reportLanguage}')`);
 assert.match(run('reportPrintDocument()'),/reportMapPage reportMapLandscape/);
 run('GeoUI.data.main_boundary={points:[[10,55],[10.01,55],[10.01,55.2],[10,55.2]]}');
 assert.doesNotMatch(run('reportPrintDocument()'),/class="report reportMapPage reportMapLandscape"/);
 run('GeoUI.data.main_boundary={points:[]}');
 // Narrow and concave districts retain readable numbers anchored to their own polygon.
 run('Workspace.setReportShowNumbers(true)');
 const concave=[[0,0],[100,0],[100,20],[20,20],[20,100],[0,100]];
 c.concaveFixture=concave;
 assert(run("ReportMap.inside([ReportMap.label(concaveFixture,'120').x,ReportMap.label(concaveFixture,'120').y],concaveFixture)"));
 assert.equal(run("ReportMap.label([[0,0],[2,0],[2,100],[0,100]],'120').size"),11);
 for(const [width,height,count] of [[800,640,60],[320,260,30]]){
  const cards=Array.from({length:count},(_,i)=>({id:'label-'+i,number:String(101+i),points:[[100+i%10,100+Math.floor(i/10)],[101+i%10,100+Math.floor(i/10)],[101+i%10,101+Math.floor(i/10)],[100+i%10,101+Math.floor(i/10)]]}));
  c.labelFixtures=cards;const labels=JSON.parse(run(`JSON.stringify(ReportMap.labels(labelFixtures,${width},${height}))`));
  assert.equal(labels.length,count);assert(labels.every(l=>!l.overflow&&l.size>=11&&l.size<=13));
  for(let i=0;i<labels.length;i++){const a=labels[i];assert(a.x-a.width/2>=3&&a.x+a.width/2<=width-3);assert(a.y-a.height/2>=3&&a.y+a.height/2<=height-3);
   for(const b of labels.slice(i+1))assert(Math.abs(a.x-b.x)>=(a.width+b.width)/2||Math.abs(a.y-b.y)>=(a.height+b.height)/2,'Number labels must not overlap');
  }
  assert.equal(run(`JSON.stringify(ReportMap.labels(labelFixtures,${width},${height}))`),JSON.stringify(labels),'Placement must be repeatable');
 }
 const packed=JSON.parse(run('JSON.stringify(ReportMap.labels(labelFixtures,90,60))'));
 assert(packed.some(l=>l.overflow),'Overcrowded viewports must report numbers without room instead of painting overlapping labels');
 const beforePlanned=run('JSON.stringify(state)');
 const expectedReport=run("JSON.stringify(Workspace.reportInventory(...Workspace.periodBounds('service')))");
 run("state.cards.push({id:'planned',number:'PLANNED-999',planned:true,geo_polygon:[[1,1],[2,1],[2,2]]});state.completions.push({card_id:'planned',date:state.today});");
 assert.equal(run("JSON.stringify(Workspace.reportInventory(...Workspace.periodBounds('service')))"),expectedReport);
 assert.equal(run("ReportMap.cards().some(c=>c.id==='planned')"),false);
 assert.doesNotMatch(run("s13Appendix('service')"),/PLANNED-999/);
 run("state.cards.find(c=>c.id==='planned').planned=false");
 assert.equal(run("ReportMap.cards().some(c=>c.id==='planned')"),true);
 assert.match(run("s13Appendix('service')"),/PLANNED-999/);
 c.beforePlanned=beforePlanned;run('state=JSON.parse(beforePlanned)');
 const savedCards=run('JSON.stringify(state.cards)');
 run("state.cards=[{id:'escaped',number:'<unsafe>',geo_polygon:[[10,10],[11,10],[11,100]]}]");
 const overlay=run('ReportMap.overlays(p=>p,320,260,new Set())');
 assert.match(overlay.markup,/&lt;unsafe&gt;/);assert.doesNotMatch(overlay.markup,/<unsafe>/);assert.match(overlay.markup,/<line/);
 assert(overlay.markup.lastIndexOf('<line')<overlay.markup.indexOf('<text'),'All leader lines are painted behind every number');
 c.savedCardsFixture=savedCards;run('state.cards=JSON.parse(savedCardsFixture)');
 const markers=[],leaders=[],layer=()=>({addTo(){return this;},bindTooltip(){return this;}});
 c.L={polygon:layer,divIcon:options=>options,marker(at,options){markers.push({at,options});return layer();},polyline(points){leaders.push(points);return layer();}};
 run("state.cards=[{id:'small',number:'120',geo_polygon:[[10,10],[11,10],[11,100]]}];ReportMap.map={getSize:()=>({x:320,y:260}),latLngToContainerPoint:p=>({x:p[1],y:p[0]}),containerPointToLatLng:p=>({lng:p[0],lat:p[1]})};ReportMap.layer={clearLayers(){}};ReportMap.draw()");
 assert.equal(markers.length,1);assert.match(markers[0].options.icon.html,/>120</);assert.equal(leaders.length,1);
 assert(leaders[0][0].lng>=10&&leaders[0][0].lng<=11,'The leader must start inside its own narrow district');
 run('state.cards=JSON.parse(savedCardsFixture);ReportMap.map=null;ReportMap.layer=null');
 const notices=[],tileErrors=[];c.notices=notices;c.L={map(){return {remove(){},attributionControl:{setPrefix(){}},on(){}};},tileLayer(){return {addTo(){return this;},on(name,fn){if(name==='tileerror')tileErrors.push(fn);}};},layerGroup(){return {addTo(){return this;}};}};
 run('savedFailed=ReportMap.failed;ReportMap.failed=function(error){notices.push(error.message);return savedFailed.call(this,error)};ReportMap.points=()=>[[10,55]];ReportMap.fit=()=>{};ReportMap.draw=()=>{};ReportMap.mount()');tileErrors[0]();tileErrors[0]();assert.equal(notices.length,1,'Repeated tile failures show one notice for the current map');run('ReportMap.mount()');tileErrors[0]();assert.equal(notices.length,1,'A removed map must not show a stale failure');tileErrors[1]();assert.equal(notices.length,2);
 // A partially loaded map must still time out; stale timers must not affect a new map.
 const timers=new Map();let timerId=0,events={},loading=true;
 c.setTimeout=fn=>{timers.set(++timerId,fn);return timerId;};
 c.clearTimeout=id=>timers.delete(id);
 c.L.tileLayer=()=>({addTo(){return this;},on(name,fn){events[name]=fn;},isLoading:()=>loading});
 run('ReportMap.mount()');
 const staleTimer=timers.get(run('ReportMap.tileTimeout'));
 run('ReportMap.mount()');
 const currentTimer=run('ReportMap.tileTimeout');
 staleTimer();
 assert.equal(run('ReportMap.tileTimeout'),currentTimer,'A stale timer cannot retire the active timer');
 events.tileload();timers.get(currentTimer)();
 assert.equal(notices.length,3,'A single successful tile must not suppress timeout for pending tiles');
 assert.equal(run('ReportMap.tileFailed'),true);
 run('ReportMap.mount()');events.tileload();loading=false;events.load();
 assert.equal(run('ReportMap.tileTimeout'),null,'A fully loaded map cancels its timeout');
 loading=true;events.loading();assert.notEqual(run('ReportMap.tileTimeout'),null,'A new loading cycle is bounded');
 run('ReportMap.dispose()');
 console.log('Report language: calendar/service/rolling boundaries, repeated and archived events, known dates, current assignment aggregates, chart/table equality, private-data omission and unchanged original Danish form passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
