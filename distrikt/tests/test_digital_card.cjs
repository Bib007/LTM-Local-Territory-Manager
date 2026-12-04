// Only fictional cards and the public blank form; never a user's data folder.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'../app',name),'utf8');
const template='data:image/png;base64,'+fs.readFileSync(path.join(__dirname,'../templates/S-12-source.png')).toString('base64');
const fetched=[],images=[];
class ImageStub{set src(value){if(value.startsWith('data:image/png')){this.naturalWidth=2000;this.naturalHeight=1288;if(ImageStub.failTemplate){this.onerror();return;}}else images.push(decodeURIComponent(value.split(',').slice(1).join(',')));this.onload();}}
class ReaderStub{readAsDataURL(){this.result=template;this.onload();}}
const canvas={getContext:()=>({drawImage(){}}),toBlob(fn){fn({type:'image/png'});}};
const context={console,Date,Intl,Number,String,Math,JSON,Map,Set,WeakMap,Array,Object,Promise,setTimeout,clearTimeout,
 Image:ImageStub,FileReader:ReaderStub,location:{origin:'http://127.0.0.1:9999'},window:{addEventListener(){}},
 document:{getElementById:()=>({open:false}),querySelector:()=>({content:'FICTIONAL_TOKEN'}),addEventListener(){},createElement(kind){assert.equal(kind,'canvas');return canvas;}},
 fetch:async url=>{fetched.push(url);assert.equal(url,'/s12-template.png','Only the local blank template may be fetched');return {ok:true,blob:async()=>({type:'image/png'})};},
 GeoUI:{data:{roads:[],buildings:[]}},RoadSearch:{normalize:s=>s.toLowerCase()}};
vm.createContext(context);vm.runInContext(read('i18n.js'),context);vm.runInContext(read('map-export.js'),context);vm.runInContext(read('share-ui.js'),context);
const app=read('app.js');vm.runInContext(app.slice(0,app.indexOf("document.addEventListener('input'")),context);
const run=s=>vm.runInContext(s,context);
run(`state={today:'2026-10-17',cards:[{id:'fake',number:'PRIVATE_NUMBER',name:'PRIVATE_NAME',addresses:[{road:'PRIVATE_IB_ROAD',numbers:'99',count:1}]}],ib:[{card_id:'fake',road:'PRIVATE_IB_ROAD',number:'99'}],publishers:[{name:'PRIVATE_PERSON'}],loans:[],notes:[{text:'PRIVATE_NOTE'}],public_maps:[],areas:[]};`);
context.recipe={publicCard:{id:'fake',number:'F120',name:'Fiktivt byområde & <prøve>',map_color:'#477596',geo_polygon:[[10,55],[10.02,55],[10.02,55.02],[10,55.02]],addresses:[{road:'PRIVATE_INJECTED',numbers:'99',count:5}],ib:'PRIVATE_IB'},publicMembers:[{id:'public-a',road:'Fiktiv Vej',number:'1',lng:10.005,lat:55.005,count:1,notes:'PRIVATE_MEMBER_NOTE'},{id:'public-b',road:'Fiktiv Vej',number:'3',lng:10.01,lat:55.01,count:2}],publicTemplate:template};
context.GeoUI.addresses=()=>[];
context.GeoUI.ignored=()=>new Set();
const attributedSvg=run(`(() => {
 const c=card('fake');
 c.geo_addresses=recipe.publicMembers.map(a=>({...a,source:'Overture Maps',digital_map_allowed:true,
     source_notices:['Fiktiv kilde & licens']}));
 try {
  const output=MapExport.svg(c.id);
  c.geo_addresses[0].digital_map_allowed=false;
  let denied=false;
  try {MapExport.svg(c.id);} catch(error) {denied=/vilkår|terms/.test(error.message);}
  return {output,denied};
 } finally {delete c.geo_addresses;}
})()`);
assert.match(attributedSvg.output,/Fiktiv kilde &amp; licens/);
assert.equal((attributedSvg.output.match(/Fiktiv kilde/g)||[]).length,1);
assert.doesNotMatch(attributedSvg.output,/Adresser: DAR/);
assert.equal(attributedSvg.denied,true);
const before=run('JSON.stringify(state)'),svg=run("MapExport.svg('fake',recipe)");
assert(svg.includes('DIGITALT DISTRIKTSKORT'));assert(svg.includes('Kortets printforside'));assert(svg.includes('viewBox="0 0 146 94"'));assert(svg.includes(template));assert(svg.includes('Fiktivt byområde &amp; &lt;prøve&gt;'));assert(svg.includes('Fiktiv Vej 1-3'));assert(svg.includes('>3 besøg</text>'));assert(!svg.includes('PRIVATE_'));assert(!svg.includes('<foreignObject'));assert(!svg.includes('<script'));assert.equal((svg.match(/<circle /g)||[]).length,3);
context.withIB={...context.recipe,publicMembers:[...context.recipe.publicMembers,
 {id:'saved-point',road:'Fiktiv prøvevej',number:'35',lng:10.013,lat:55.013,count:1,saved_point:true,notes:'PRIVATE_IB_NOTE'}]};
const withIB=run("MapExport.svg('fake',withIB)");
assert.match(run("MapExport.svg('fake',{...withIB,sharedPdf:true})"),/Vend telefonen for et bedre overblik|Rotate your phone for a better view/);
assert.match(run("MapExport.svg('fake',{...withIB,sharedPdf:true})"),/data-rotation-hint="true" transform="translate\(1738 1504\)"/);
assert.doesNotMatch(withIB,/data-rotation-hint/);
const hiddenNumbers=run("MapExport.svg('fake',{...withIB,sharedPdf:true,showHouseNumbers:false})");assert.equal((hiddenNumbers.match(/<circle [^>]+fill="#c62828"/g)||[]).length,4,'All saved visit dots remain');assert.doesNotMatch(hiddenNumbers,/data-number-leader/);assert.doesNotMatch(hiddenNumbers,/>35<\/text>/);
const ordinary=run("MapExport.svg('fake',{...withIB,publicMembers:withIB.publicMembers.map(({saved_point,notes,...address})=>address)})");
assert.equal(withIB,ordinary,'IB status cannot affect the public drawing, numbers, rows, or totals');
assert.equal((withIB.match(/<circle [^>]+fill="#c62828"/g)||[]).length,4);
assert.match(withIB,/>35<[/]text>/,'Approved public house number is shown');
assert.match(withIB,/>4<[/]text><text x="1652" y="330"[^>]*>gemte adressepunkter<[/]text>/);
assert.match(withIB,/Fiktiv prøvevej 35/,'The public front includes the address like any other address');
assert.doesNotMatch(withIB,/resterende besøg|PRIVATE_IB_NOTE|#657888/);
const separateCoordinates={...context.recipe,publicMembers:[...context.recipe.publicMembers,{id:'public-c',road:'Fiktiv Vej',number:'1',lng:10.015,lat:55.015,count:1}]};
context.separateCoordinates=separateCoordinates;const separateCoordinatesSvg=run("MapExport.svg('fake',separateCoordinates)");assert.equal((separateCoordinatesSvg.match(/<circle /g)||[]).length,4);assert.equal((separateCoordinatesSvg.match(/>1<[/]text>/g)||[]).length,2,'Same house number at separate coordinates keeps both visit-point clusters');
assert.equal(run('JSON.stringify(state)'),before);assert.equal(fetched.length,0,'Pure rendering does not fetch anything');
const muted=svg.match(/<g data-map-background="muted" opacity=".3">([\s\S]*?)<\/g>/);assert(muted,'Public digital background is muted');assert(!muted[1].includes('<circle'));assert(!muted[1].includes('paint-order'));assert(!muted[1].includes('stroke-dasharray'));
context.raster={...context.recipe,backgroundImage:'data:image/png;base64,AAAA',viewBounds:[10,55,10.02,55.02]};const rasterSVG=run("MapExport.svg('fake',raster)");assert.match(rasterSVG,/<g data-map-background="muted" opacity=".3"><image /);assert.equal((rasterSVG.match(/<circle /g)||[]).length,3);assert(!rasterSVG.includes('PRIVATE_'));
context.GeoUI.data.dividers=[{divider_type:'river',points:[[10,55.005],[10.02,55.015]],notes:'PRIVATE_DIVIDER_NOTE'},{divider_type:'rail',points:[[10,55.015],[10.02,55.005]],name:'PRIVATE_UNUSED_LABEL'}];
const naturalSVG=run("MapExport.svg('fake',recipe)"),naturalLayer=naturalSVG.match(/<g data-map-background="muted" opacity=".3">([\s\S]*?)<\/g>/)[1];assert.match(naturalLayer,/stroke="#5598bf"/);assert.match(naturalLayer,/stroke="#69737c"/);assert(!naturalLayer.includes('<circle'));assert(!naturalLayer.includes('stroke-dasharray="12 7"'));assert(!naturalSVG.includes('PRIVATE_'));assert.equal((naturalSVG.match(/<circle /g)||[]).length,3);context.GeoUI.data.dividers=[];
assert.throws(()=>run("MapExport.svg('fake',{...recipe,publicTemplate:'https://example.invalid/private.png'})"),/printforside/);
assert.throws(()=>run("MapExport.svg('fake',{...recipe,publicTemplate:''})"),/printforside/);
assert.equal(run("JSON.stringify(frontRows({addresses:[{road:'Fiktiv Vej',numbers:'1, 3',count:3}]}))"),JSON.stringify([{label:'Fiktiv Vej 1-3',count:3}]),'Physical front and miniature share the row formatter');
context.manualRecipe={publicCard:{id:'manual',number:'F125',name:'Fiktivt manuelt kort',map_color:'#477596',public_dates:{completed:null,assigned:null}},publicMembers:[],manualFrontRows:[{road:'Prøvevej',numbers:'2–8',count:null,count_unknown:true},{road:'Sikker Sti',numbers:'hele vejen',count:4,count_unknown:false}],manualIBWithheld:true,publicTemplate:template};
const manualSvg=run("MapExport.svg('manual',manualRecipe)");assert(manualSvg.includes('Geografisk kortvisning mangler'));assert(manualSvg.includes('Prøvevej 2–8'));assert(manualSvg.includes('ukendt'));assert(manualSvg.includes('Sikker Sti hele vejen'));assert(manualSvg.includes('4 besøg'));assert(!manualSvg.includes('0 besøg'));assert(!manualSvg.includes('circle '));assert(!manualSvg.includes('PRIVATE_'));assert(!/=["'](?:NaN|Infinity)/.test(manualSvg));
const filtered=run("MapExport.svg('manual',{...manualRecipe,manualFrontRows:manualRecipe.manualFrontRows.slice(1)})");assert(!filtered.includes('Prøvevej'));assert(filtered.includes('Sikker Sti'));
const crowded=JSON.parse(JSON.stringify(context.recipe));crowded.publicCard.number='FIKTIVT-LANGT-KORTNUMMER-123456';crowded.publicCard.name='Fiktivt meget langt distriktsnavn med æøå og mange brede bogstaver WWWWWWWWWWWWWWWWWWWWWWWWWWWWWW';crowded.publicMembers=Array.from({length:22},(_,i)=>({id:'fiction'+i,road:'Fiktiv lang vej '+String(i+1).padStart(2,'0'),number:String(i+1),lng:10.002+i*.0005,lat:55.002+i*.0005,count:1}));context.crowded=crowded;
const large=run("MapExport.svg('fake',crowded)");for(let i=1;i<=22;i++)assert(large.includes('Fiktiv lang vej '+String(i).padStart(2,'0')));assert(!large.includes('PRIVATE_'));
const empty=run("MapExport.svg('fake',{...recipe,publicMembers:[],publicCard:{...recipe.publicCard,name:''}})");assert(empty.includes('>0 besøg</text>'));assert(!/=["'](?:NaN|Infinity)/.test(empty));
if(process.argv[2]==='--preview-dir'){
 const folder=process.argv[3];assert(folder);fs.mkdirSync(folder,{recursive:true});for(const [name,data]of [['normal',svg],['crowded',large],['empty',empty]])fs.writeFileSync(path.join(folder,name+'.svg'),data);
}
(async()=>{
 const png=await run("MapExport.blob('fake','local',recipe)");assert.equal(png.type,'image/png');assert.deepEqual(fetched,['/s12-template.png']);assert(images.at(-1).includes('Kortets printforside'));assert(!images.at(-1).includes('PRIVATE_'));assert.equal(canvas.width,2200);assert.equal(canvas.height,1560);
 await run("MapExport.blob('fake','local',recipe)");assert.equal(fetched.length,1,'Cache only the blank public template');
 const savedFetch=context.fetch;context.fetch=async()=>({ok:false});run('MapExport.templatePromise=null');await assert.rejects(run("MapExport.blob('fake','local',recipe)"),/printforside/);assert.equal(run('MapExport.exporting'),false);assert.equal(run('MapExport.templatePromise'),null);context.fetch=savedFetch;
 await run("MapExport.blob('fake','local',recipe)");assert.equal(fetched.length,2,'A failed template load can be retried');
 run('MapExport.templatePromise=null');ImageStub.failTemplate=true;await assert.rejects(run("MapExport.blob('fake','local',recipe)"),/beskadiget/);assert.equal(run('MapExport.exporting'),false);assert.equal(run('MapExport.templatePromise'),null);ImageStub.failTemplate=false;
 await run("MapExport.blob('manual','local',manualRecipe)");assert(images.at(-1).includes('Geografisk kortvisning mangler'));assert(images.at(-1).includes('Prøvevej 2–8'));assert(!images.at(-1).includes('PRIVATE_'));
 run(`let blobOptions;api=async(url,data)=>{if(url!='/api/share/prepare'||data.card_id!=='fake')throw Error('Unexpected API call');return {json:async()=>({...manualRecipe,card:{...manualRecipe.publicCard,id:'fake'},manual_front_rows:manualRecipe.manualFrontRows,fingerprint:'manual-fingerprint',render_revision:7,geography_missing:true,manual_ib_withheld:true})};};DistrictMap={map:{},id:'fake'};MapBackground={change:async()=>{throw Error('Manual card must not request map tiles');}};MapExport.blob=async(id,background,options)=>{blobOptions={id,background,options};return {type:'image/png'};};openDialog=html=>{previewHTML=html;};`);
 await run("ShareUI.prepare('fake')");assert.equal(run('ShareUI.pending.render_revision'),7);assert.equal(run('ShareUI.pending.fingerprint'),'manual-fingerprint');assert.equal(run('ShareUI.pending.card_id'),'fake');assert.equal(run('blobOptions.background'),'local');assert.equal(run('blobOptions.options.manualFrontRows.length'),2);assert(run('previewHTML').includes('Nogle manuelle vejlinjer er udeladt'));assert(!run('previewHTML').includes('PRIVATE_'));assert(run('previewHTML').includes('shareApproved'));
 assert.equal(run('JSON.stringify(state)'),before);
 console.log('Digital QR image: public-only miniature, shared front rows, escaping, dense/empty cards, local asset/retry, unchanged PNG size and explicit approval payload passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});

// Dense labels are optional; approved saved visit dots are never discarded.
const labelFallbackCase=run("MapExport.publicVisitLayout(Array.from({length:900},(_,i)=>({x:700,y:700,number:String(i+1),count:1})),900)");
assert.equal((labelFallbackCase.dots.match(/<circle /g)||[]).length,900);
assert.ok(labelFallbackCase.labels.length<900,'Some labelFallbackCase numbers are omitted instead of blocking publication');
assert.ok(labelFallbackCase.labels.length>0,'Numbers that do fit remain');
assert.equal((labelFallbackCase.leaders.match(/data-number-leader/g)||[]).length<=labelFallbackCase.labels.length,true);
