'use strict';
// Mounted only by a synthetic Desktop host with an authenticated review callback.
function mountPublisherReview(root, view, decide, language='da') {
  const english=language==='en';
  const t=(da,en)=>english?en:da;
  const make=(tag,text)=>{
    const node=root.ownerDocument.createElement(tag);
    node.textContent=text;
    return node;
  };
  if(root.children.length||typeof decide!=='function') throw new TypeError('Invalid review host');
  const box=make('fieldset',''), status=make('p','');
  status.setAttribute('role','status');
  box.append(make('legend',t('Forslag til ny forkynder','New publisher proposal')),
    make('strong',view.name+' · '+view.group), make('p',view.reason));
  let live=true, busy=false;
  async function submit(data) {
    if(!live||busy) return;
    busy=true;
    box.disabled=true;
    status.textContent=t('Gemmer…','Saving…');
    try {
      const result=await decide({...data,expected:view.version});
      if(!live) return;
      if(result?.decision!==data.decision) throw new Error();
      box.remove();
      status.textContent=t('Afgørelsen er gemt.','Decision saved.');
    } catch {
      if(live) status.textContent=t('Afgørelsen kunne ikke bekræftes. Genåbn forslaget.',
        'Could not confirm the decision. Reopen the proposal.');
    }
  }
  function button(label,action) {
    const b=make('button',label);
    b.type='button';
    b.addEventListener('click',action);
    box.append(b);
    return b;
  }
  let input;
  if(view.duplicate) {
    const warning=make('p',t('Navnet findes allerede. Vælg en person fra samme gruppe eller angiv et unikt navn.',
      'This name already exists. Choose a person in this group or enter a unique name.'));
    warning.setAttribute('role','alert');
    box.append(warning);
    for(const person of view.matches) {
      const label=person.name+' · '+person.group;
      if(person.selectable) button(t('Vælg eksisterende · ','Use existing · ')+label,
        ()=>submit({decision:'existing',existing_id:person.id}));
      else box.append(make('p',label+t(' · Anden gruppe',' · Different group')));
    }
    const label=make('label',t('Unikt navn','Unique name'));
    input=make('input','');
    input.maxLength=100;
    input.autocomplete='off';
    label.append(input);
    box.append(label);
  }
  const create=button(t('Opret ny person','Create new person'),()=>submit(input?
    {decision:'create',new_name:input.value.trim()}:{decision:'create'}));
  if(input) {
    create.disabled=true;
    input.addEventListener('input',()=>{
      const key=s=>s.trim().normalize('NFC').replace(/\s+/gu,' ').toLowerCase();
      create.disabled=!key(input.value)||key(input.value)===key(view.name);
    });
  }
  button(t('Afvis forslag','Reject proposal'),()=>submit({decision:'reject'}));
  root.replaceChildren(box,status);
  return ()=>{live=false;root.replaceChildren();};
}
