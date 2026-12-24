import {mountCongregationStats} from './congregation-stats-view.mjs';

// The host enables this only after the authenticated disposable fixture
// has confirmed its explicitly opted-in statistics capability.
export function mountFixtureStatistics(root,{send,language='da'}) {
  const wait=root.ownerDocument.createElement('p');
  const panel=root.ownerDocument.createElement('section');
  wait.setAttribute('role','status');
  root.append(wait,panel);
  root.hidden=false;
  const stats=mountCongregationStats(panel);
  let live=true, done=false, summary=null;
  function paint() {
    if(!live) return;
    wait.hidden=done;
    wait.textContent=done?'':language==='en'?'Loading congregation statistics…':'Henter menighedens statistik…';
    if(done) stats.paint(summary,language);
  }
  paint();
  void (async()=>{
    try {
      const result=await send('statistics.congregation',{});
      if(!live) return;
      summary=result;
    } catch { if(!live) return; summary=null; }
    done=true;
    paint();
  })();
  return {setLanguage(next){if(language!==next){language=next;paint();}},
    dispose(){live=false;summary=null;stats.destroy();root.replaceChildren();root.hidden=true;}};
}
