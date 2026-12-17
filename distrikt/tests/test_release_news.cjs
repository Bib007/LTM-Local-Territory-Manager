'use strict';
const assert=require('node:assert/strict'),news=require('../app/release-news.js');
const all=()=>true;
assert.equal(news.render('1.16.0-beta.2',{has:all}),'');
assert.equal(news.render('1.16.1',{has:all}),'');
for(const version of ['1.16.0-beta.3','1.16.0-beta.10','1.16.0']){
 const danish=news.render(version,{has:all}),english=news.render(version,{lang:'en',has:all});
 assert.match(danish,/Søg efter specifik forkynder/);
 assert.match(danish,/<div class="recapNews" role="complementary">/);
 assert.doesNotMatch(danish,/<aside/);
 assert.match(english,/Search for a specific publisher/);
 assert.match(english,/Territory desk/);
 assert.doesNotMatch(danish,/<img|publisher-lookup-da\.png|data-action="publisher-cards"/);
 assert.doesNotMatch(english,/<img|publisher-lookup-en\.png|data-action="publisher-cards"/);
 assert.equal(news.render(version,{has:(...rights)=>!rights.includes('publishers.view')}),'');
}
assert.doesNotMatch(news.render('1.16.0-beta.4',{has:all}),/Vejledende mål/);
assert.match(news.render('1.16.0-beta.5',{lang:'en',has:all}),/Dashboard targets/);
assert.doesNotMatch(news.render('1.16.0-beta.5',{has:(...rights)=>!rights.includes('history.view')}),/Vejledende mål/);
const item={...news.items[0],image:{src:'/recap-news/fictional.png',alt:{da:'Fiktivt skærmbillede',en:'Fictional screenshot'}}};
assert.match(news.render('1.16.0',{lang:'en',has:all,records:[item]}),/alt="Fictional screenshot"/);
assert.match(news.open(item.id,'1.16.0',{has:all,records:[item]}),/recapNewsLarge/);
assert.equal(news.open(item.id,'1.16.0',{has:()=>false,records:[item]}),null);
const external={...item,image:{...item.image,src:'https://example.com/image.png'}};
assert.doesNotMatch(news.render('1.16.0',{has:all,records:[external]}),/<img|example\.com/);
console.log('Versioned release news: matching, permissions, optional local images and translations passed.');
