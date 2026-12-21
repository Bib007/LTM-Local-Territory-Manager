'use strict';
const assert=require('node:assert/strict'),news=require('../app/release-news.js');
const all=()=>true;
assert.equal(news.render('1.16.0-beta.2',{has:all}),'');
assert.equal(news.render('1.16.1',{has:all}),'');
for(const version of ['1.16.0-beta.3','1.16.0-beta.10','1.16.0']){
 const danish=news.render(version,{has:all}),english=news.render(version,{lang:'en',has:all});
 assert.match(danish,/Søg efter specifik forkynder/);
 assert.match(danish,/<article class="recapNews">/);
 assert.match(danish,/<h3 id="recapReleaseHeading">Nyt i version 1\.16<\/h3>/);
 assert.match(english,/<h3 id="recapReleaseHeading">New in version 1\.16<\/h3>/);
 assert.match(english,/Search for a specific publisher/);
 assert.match(english,/Territory desk/);
 assert.match(danish,/publisher-button-da\.png/);
 assert.match(english,/publisher-button-en\.png/);
 for(const html of [danish,english])assert.doesNotMatch(html,/data-action="publisher-cards"|recapReleaseVersion/);
 assert.equal(news.render(version,{has:(...rights)=>!rights.includes('publishers.view')}),'');
}
assert.doesNotMatch(news.render('1.16.0-beta.4',{has:all}),/To grænser/);
assert.match(news.render('1.16.0-beta.5',{lang:'en',has:all}),/Two dashboard limits/);
assert.match(news.render('1.16.0-beta.9',{has:all}),/Eksemplet viser 12 og 4 måneder/);
assert.doesNotMatch(news.render('1.16.0-beta.9',{has:(...rights)=>!rights.includes('history.view')}),/To grænser|dashboard-limits/);
const item={...news.items[0],image:{src:'/recap-news/fictional.png',alt:{da:'Fiktivt skærmbillede',en:'Fictional screenshot'}}};
assert.match(news.render('1.16.0',{lang:'en',has:all,records:[item]}),/alt="Fictional screenshot"/);
const external={...item,image:{...item.image,src:'https://example.com/image.png'}};
assert.doesNotMatch(news.render('1.16.0',{has:all,records:[external]}),/<img|example\.com/);
console.log('Versioned release highlights: matching, permissions, optional local images and translations passed.');
