import {groupRoster} from './group-roster.mjs';
import {mountNormalPublisherProposal} from './group-publisher-proposal.mjs';
import {mountGroupRoster} from './group-roster-view.mjs';
import {mountCongregationStats} from './congregation-stats-view.mjs';

const COPY = {
  da:{group:'Min gruppe',stats:'Menighedens statistik',loading:'Henter…'},
  en:{group:'My group',stats:'Congregation statistics',loading:'Loading…'},
};
const OPERATIONS = {group:'groups.mine',stats:'statistics.congregation'};
const exactMembers = value => value && typeof value==='object' && !Array.isArray(value) &&
  Object.keys(value).length===1 && Array.isArray(value.members);

// Only a trusted normal HAOS composition can supply these transports. No
// local role, fixture, alternate group or statistics filter is accepted.
export function mountHAOSCongregationView(root,{send,language='da',group,statistics,proposals=false}={}) {
  if (!root?.ownerDocument || root.children.length || typeof send!=='function' ||
      typeof group!=='boolean' || typeof statistics!=='boolean' || typeof proposals!=='boolean' ||
      (proposals && !group) || (!group && !statistics))
    throw new TypeError('Guarded congregation composition required');
  const doc = root.ownerDocument, actions = doc.createElement('div'), view = doc.createElement('section');
  const status = doc.createElement('p'), buttons = {};
  actions.className = 'congregation-tabs';
  status.setAttribute('role','status');
  root.append(actions,status,view);
  for (const [tab,enabled] of [['group',group],['stats',statistics]]) {
    if (!enabled) continue;
    const button = doc.createElement('button');
    button.type = 'button';
    button.addEventListener('click',()=>load(tab));
    actions.append(button);
    buttons[tab] = button;
  }
  let live=true, selected=null, pending=false, roster=null, stats=null, proposal=null, data=null, options={};
  let proposalRoot=null, proposalRoster=null;
  function paint() {
    if (!live) return;
    const locale=language==='en'?'en':'da', words=COPY[locale];
    for (const [tab,button] of Object.entries(buttons)) {
      button.textContent=words[tab];
      button.disabled=pending;
      button.setAttribute('aria-pressed',String(tab===selected));
    }
    status.textContent=pending?words.loading:'';
    if (pending) return;
    roster?.paint(groupRoster(data,{...options,language:locale}),locale);
    stats?.paint(data,locale);
    proposal?.setLanguage(locale);
  }
  function resetProposal() {
    proposal?.dispose();
    proposal=proposalRoot=proposalRoster=null;
  }
  function clearViews() {
    roster?.destroy();
    stats?.destroy();
    roster=stats=data=null;
    options={};
    // Keep proposal editing state only within the still-authorized view.
    view.replaceChildren();
  }
  async function load(tab) {
    if (!live || pending || !Object.hasOwn(buttons,tab)) return;
    clearViews();
    selected=tab;
    pending=true;
    paint();
    try {
      const result=await send(OPERATIONS[tab],{});
      if (!live) return;
      data=tab==='group'?exactMembers(result)?result.members:null:result;
    } catch { data=null; }
    finally {
      if (live) {
        pending=false;
        if (tab==='group') {
          const groupRoot=doc.createElement('section');
          view.append(groupRoot);
          roster=mountGroupRoster(groupRoot,filter=>{options=filter;paint();});
          if (!proposals || groupRoster(data).status==='unavailable') {
            resetProposal();
          } else {
            const rosterIdentity=JSON.stringify(data.map(({row_ref,display_name})=>[row_ref,display_name]));
            if (proposalRoster!==rosterIdentity)resetProposal();
            if (!proposal) {
              proposalRoot=doc.createElement('section');
              proposal=mountNormalPublisherProposal(proposalRoot,{send,language});
              proposalRoster=rosterIdentity;
            }
            view.append(proposalRoot);
          }
        } else {
          // A subview hides its root when disposed. Keep that state local
          // to statistics so it cannot hide the next group view.
          const statsRoot=doc.createElement('section');
          view.append(statsRoot);
          stats=mountCongregationStats(statsRoot);
        }
        paint();
      }
    }
  }
  root.hidden=false;
  paint();
  return {setLanguage(next){if(language!==next){language=next;paint();}}, dispose(){
    live=false;
    clearViews();
    resetProposal();
    root.replaceChildren();
    root.hidden=true;
  }};
}
