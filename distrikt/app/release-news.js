'use strict';
// Bundled product news is separate from the activity log and login window.
// Use fictional screenshots only. Each optional image has localized alt text.
const ReleaseNews=(()=>{
 const items=Object.freeze([{
  id:'specific-publisher',version:'1.16.0',firstBeta:3,
  rights:['cards.view','loans.view','publishers.view'],
  title:{da:'Søg efter specifik forkynder',en:'Search for a specific publisher'},
  body:{da:'Under Daglig brug kan du vælge en bestemt forkynder og se, hvilke distriktskort vedkommende har fået udleveret.',
        en:'In Territory desk, you can select a specific publisher and see which territory cards they currently have on loan.'},
  image:{src:'/recap-news/publisher-button-da.png',srcEn:'/recap-news/publisher-button-en.png',
         alt:{da:'Daglig brug med knappen Se specifik forkynders kort fremhævet.',en:'Territory desk with the View a specific publisher’s cards button highlighted.'}}
 },{
  id:'dashboard-goals',version:'1.16.0',firstBeta:5,
  rights:['cards.view','loans.view','history.view','publishers.view','notes.view','geo.view'],
  title:{da:'To grænser på forsiden',en:'Two dashboard limits'},
  body:{da:'Sæt en vejledende grænse for det ældste ledige kort og en anden for den gennemsnitlige udlånstid. Eksemplet viser 12 og 4 måneder. Grænserne ændrer ikke udlånsreglerne.',
        en:'Set one advisory limit for the oldest available territory and another for the average time on loan. The example uses 12 and 4 months. Limits do not change the loan rules.'},
  image:{src:'/recap-news/dashboard-limits-da.png',srcEn:'/recap-news/dashboard-limits-en.png',
         alt:{da:'Ældste kort i rækken med en grænse på 12 måneder og gennemsnitlig udlånstid med en grænse på 4 måneder.',en:'Oldest territory in the queue with a 12-month limit and average time on loan with a 4-month limit.'}}
 },{
  id:'available-card-numbers',version:'1.16.1',firstBeta:3,
  rights:['cards.view'],
  title:{da:'Se ledige kortnumre',en:'Find available territory numbers'},
  body:{da:'Åbn Distriktskort. Vælg Kortværktøjer, og tryk på Ledige kortnumre for at se, hvilke numre der er ledige.',
        en:'Open Territory cards. Choose Card tools, then select Available card numbers to see which numbers are available.'},
  image:{src:'/recap-news/available-numbers-da.png',srcEn:'/recap-news/available-numbers-en.png',
         alt:{da:'Kortværktøjer er åbnet, og knappen Ledige kortnumre er fremhævet.',en:'Card tools is open with the Available card numbers button highlighted.'}}
 },{
  id:'expanded-home-history',version:'1.16.1',firstBeta:3,
  rights:['cards.view','loans.view','history.view','publishers.view','notes.view','geo.view','dashboard.view'],
  title:{da:'Større historikvisning på forsiden',en:'Larger history chart on the home page'},
  body:{da:'Vælg Vis flere års historik på forsiden. Du kan se frem til næste planlagte KTM-besøg og tjekke den gennemsnitlige udlånstid for hver måned.',
        en:'Choose View several years of history on the home page. See the timeline up to the next scheduled circuit overseer visit and check the average time on loan for each month.'}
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
  const highlights=visible(version,has,records).map(item=>{
   const src=localImage(item,l);
   const image=src?`<figure class="recapNewsPreview"><img src="${safe(src)}" alt="${safe(item.image.alt[l])}"><figcaption>${t('Eksempel med fiktive data','Example with fictional data')}</figcaption></figure>`:'';
   return `<article class="recapNews"><h4>${safe(item.title[l])}</h4><p>${safe(item.body[l])}</p>${image}</article>`;
  }).join('');
  return highlights?`<section class="recapReleaseHighlights" aria-labelledby="recapReleaseHeading"><div class="recapReleaseHeading"><h3 id="recapReleaseHeading">${t('Nyt i version 1.16','New in version 1.16')}</h3></div><div class="recapReleaseGrid">${highlights}</div></section>`:'';
 }
 return {items,render,matching};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=ReleaseNews;
