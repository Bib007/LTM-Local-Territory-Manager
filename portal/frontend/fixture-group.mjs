import {groupRoster} from './group-roster.mjs';
import {mountGroupRoster} from './group-roster-view.mjs';

export function mountFixtureGroup(root, {send, language='da', delivery=false}) {
  const view=root.ownerDocument.createElement('section');
  root.append(view);
  let live=true, members=null, options={};
  const roster=mountGroupRoster(view, filter=>{
    options=filter;
    paint();
  }, {syntheticProposalSender:send, syntheticProposalDelivery:delivery});
  function paint() {
    if (live) roster.paint(groupRoster(members,{...options,language}),language);
  }
  roster.paint({status:'loading'},language);
  root.hidden=false;
  void (async()=>{
    try {
      const response=await send('groups.mine',{});
      if(!live) return;
      members=Object.keys(response??{}).length===1 && Array.isArray(response.members)
        ? response.members : null;
    } catch { members=null; }
    paint();
  })();
  return {setLanguage(next){if(language!==next){language=next;paint();}},
    dispose(){live=false;members=null;options={};roster.destroy();view.remove();root.hidden=true;}};
}
