'use strict';
// Bundled product news is separate from the activity log and login window.
// Use fictional screenshots only. Each optional image has localized alt text.
const ReleaseNews=(()=>{
 const items=Object.freeze([{
  id:'specific-publisher',version:'1.16.0',firstBeta:3,
  rights:['cards.view','loans.view','publishers.view'],action:'publisher-cards',
  title:{da:'Søg efter specifik forkynder',en:'Search for a specific publisher'},
  body:{da:'Under Daglig brug kan du vælge en bestemt forkynder og se, hvilke distriktskort vedkommende har fået udleveret.',
        en:'In Territory desk, you can select a specific publisher and see which territory cards they currently have on loan.'},
  link:{da:'Se specifik forkynders kort',en:'View a specific publisher’s cards'},
  image:{src:'/recap-news/publisher-lookup-da.png',srcEn:'/recap-news/publisher-lookup-en.png',
         alt:{da:'Forkyndersøgning og et udleveret distriktskort med fiktive testdata',
              en:'Publisher lookup and an assigned territory card with fictional test data'}}
 },{
  id:'dashboard-goals',version:'1.16.0',firstBeta:5,
  rights:['cards.view','loans.view','history.view','publishers.view','notes.view','geo.view'],
  title:{da:'Vejledende mål på forsiden',en:'Dashboard targets'},
  body:{da:'Du kan nu sammenligne det ældste ledige kort og den gennemsnitlige udleveringstid med hver sit mål. Målene ændrer ikke eksisterende udlånsregler.',en:'Compare the oldest available territory and average time on loan against separate targets. Targets do not change the existing loan rules.'}
 }]);
 const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
 const localImage=(item,lang)=>{
  const src=lang==='en'&&item.image?.srcEn?item.image.srcEn:item.image?.src;
  return typeof src==='string'&&/^\/recap-news\/[a-z0-9-]+\.png$/.test(src)&&item.image.alt?.da&&item.image.alt?.en?src:null;
 };
 const matching=(item,version)=>{
  const match=/^(\d+\.\d+\.\d+)(?:-beta\.(\d+))?$/.exec(String(version||''));
  return !!match&&match[1]===item.version&&(!match[2]||Number(match[2])>=item.firstBeta);
 };
 const visible=(version,has,records=items)=>records.filter(item=>matching(item,version)&&has(...item.rights));
 function render(version,{lang='da',has=()=>false,records=items}={}){
  const l=lang==='en'?'en':'da',t=(da,en)=>l==='en'?en:da;
  return visible(version,has,records).map(item=>{
   const src=localImage(item,l);
   const image=src?`<button type="button" class="recapNewsPreview" data-release-news-image="${safe(item.id)}" aria-label="${safe(t('Vis billede i stor størrelse','View larger image'))}"><img loading="lazy" src="${safe(src)}" alt="${safe(item.image.alt[l])}"></button>`:'';
   // Only existing explicitly supported application actions may be linked.
   const link=item.action==='publisher-cards'&&item.link?`<button type="button" data-action="publisher-cards">${safe(item.link[l])}</button>`:'';
   return `<div class="recapNews" role="complementary"><strong>${t('Nyhed','What’s new')} · ${safe(item.title[l])}</strong><p>${safe(item.body[l])}</p>${image}${link}</div>`;
  }).join('');
 }
 function open(id,version,{lang='da',has=()=>false,records=items}={}){
  const item=visible(version,has,records).find(n=>n.id===id);
  const l=lang==='en'?'en':'da',src=item&&localImage(item,l);
  if(!src)return null;
  return `<h2>${safe(item.title[l])}</h2><img class="recapNewsLarge" src="${safe(src)}" alt="${safe(item.image.alt[l])}">`;
 }
 if(typeof document!=='undefined')document.addEventListener('click',e=>{
  const button=e.target.closest('[data-release-news-image]');if(!button)return;
  const lang=I18n.language(),html=open(button.dataset.releaseNewsImage,state.version,{lang,has:(...rights)=>ProfilesUI.has(...rights)});
  if(html)openDialog(html,lang);
 });
 return {items,render,open,matching};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=ReleaseNews;
