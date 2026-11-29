'use strict';
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
async function attempt(newRevision){
 const progress={dataset:{},textContent:''},button={disabled:false},dialog={open:true};
 const nodes={readableExportStart:button,readableExportProgress:progress,dialog};
 let finished=false,saved=false;
 const context=vm.createContext({document:{addEventListener(){}},state:{revision:'r1',cards:[]},page:'Indstillinger',openDialog:{generation:1},el:id=>nodes[id],GeoUI:{loaded:true},archiveName:()=> 'fictional.zip',AbortController,setInterval,clearInterval,setTimeout,clearTimeout,I18n:{text:s=>s,format:s=>s},saveDownload:async(_r,_n,_h,check)=>{check();saved=true;}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../app/readable-export-ui.js'),'utf8'),context);
 const ui=vm.runInContext('ReadableExportUI',context);
 ui.request=async route=>{
  if(route==='prepare'){context.state={revision:newRevision,cards:[]};return {json:async()=>({revision:'r1',editable:true,fronts:[],cards:[],token:'fictional'})};}
  if(route==='finish'){finished=true;return {};}
  if(route==='cancel')return {};
  throw Error('Unexpected request: '+route);
 };
 await ui.start();
 assert.equal(button.disabled,false);
 return {finished,saved,message:progress.textContent};
}
(async()=>{
 const same=await attempt('r1');assert.equal(same.finished,true);assert.equal(same.saved,true);
 const changed=await attempt('r2');assert.equal(changed.finished,false);assert.equal(changed.saved,false);assert.match(changed.message,/ændret/);
 console.log('Readable export survives equivalent state refresh; actual revision changes still abort.');
})().catch(e=>{console.error(e);process.exitCode=1;});
