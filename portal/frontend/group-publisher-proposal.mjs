// E69 explicitly composed synthetic group UI. The host owns session scope,
// initial capability and single-flight transport. The server derives group.
const copy = {
  da:{title:'Foreslå ny forkynder', name:'Navn', reason:'Kort begrundelse', submit:'Gem forslag',
      hint:'Forslaget bliver i din gruppe. Der oprettes ingen konto, og der sendes ingen invitation.',
      pending:'Gemmer forslaget…', done:'Gemt i Portal. Afventer Desktop.',
      latest:'Tjek seneste forslag', none:'Du har ingen forslag i denne gruppe endnu.',
      check:'Tjek modtagelse', checkAgain:'Tjek afgørelse', processed:'Behandlet i Desktop-prøven. Ingen person er oprettet.', rejected:'Afvist i Desktop-prøven.', delivered:'Modtaget i Desktop-prøven. Ikke godkendt.',
      checkError:'Modtagelsen kunne ikke bekræftes. Forslaget er ikke sendt igen.',
      invalid:'Angiv navn og en kort begrundelse uden linjeskift.',
      unknown:'Portal kunne ikke bekræfte forslaget. Tjek status, før du prøver igen.'},
  en:{title:'Suggest a new publisher', name:'Name', reason:'Short reason', submit:'Save proposal',
      hint:'The proposal stays in your group. It does not create an account or send an invitation.',
      pending:'Saving the proposal…', done:'Saved in Portal. Waiting for Desktop.',
      latest:'Check latest proposal', none:'You have no proposals in this group yet.',
      check:'Check receipt', checkAgain:'Check decision', processed:'Processed by the Desktop test. No publisher was created.', rejected:'Rejected by the Desktop test.', delivered:'Received by the Desktop test. Not approved.',
      checkError:'Receipt could not be confirmed. The proposal was not resent.',
      invalid:'Enter a name and a short reason without line breaks.',
      unknown:'Portal could not confirm the proposal. Check its status before trying again.'}
};

export function publisherProposalInput(name,reason) {
  function field(value,max) {
    // Match the server's printable-only policy; reject controls, invisible
    // formats, invalid surrogate characters and line separators.
    if (typeof value !== 'string' || Array.from(value).length>max ||
        /[\p{C}\p{Zl}\p{Zp}]|[^ \S]/u.test(value) || !value.trim())
      throw new Error('Invalid proposal');
    return value.trim();
  }
  return {name:field(name,100),reason:field(reason,240)};
}

function proposalUUID(value) {
  return typeof value==='string' &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
}
export function publisherProposalQueued(receipt) {
  return !!receipt && typeof receipt==='object' && !Array.isArray(receipt) &&
    Object.keys(receipt).length===2 && receipt.status==='pending_desktop' && proposalUUID(receipt.proposal_id);
}

export function mountPublisherProposal(root,{send,language='da',delivery=false}={}) {
  return mountProposal(root,{send,language,delivery,normal:false});
}

export function mountNormalPublisherProposal(root,{send,language='da'}={}) {
  // A normal view is mounted only by a composition with verified Desktop
  // proposal delivery and receipt support. Never accept fixture receipts.
  return mountProposal(root,{send,language,delivery:true,normal:true});
}

function mountProposal(root,{send,language,delivery,normal}) {
  if (!root?.ownerDocument || typeof send!=='function') throw new TypeError('Trusted proposal sender required');
  const doc=root.ownerDocument;
  const title=doc.createElement('h3'), hint=doc.createElement('p'), status=doc.createElement('p');
  const form=doc.createElement('form'), name=doc.createElement('input'), reason=doc.createElement('input');
  const nameLabel=doc.createElement('label'), reasonLabel=doc.createElement('label');
  const nameText=doc.createElement('span'), reasonText=doc.createElement('span');
  const submit=doc.createElement('button'), check=doc.createElement('button');
  check.type='button';
  form.autocomplete='off'; name.autocomplete=reason.autocomplete='off';
  name.type=reason.type='text';name.required=reason.required=true;
  name.maxLength=100;reason.maxLength=240;submit.type='submit';
  status.setAttribute('role','status');
  nameLabel.append(nameText,name);reasonLabel.append(reasonText,reason);
  form.append(nameLabel,reasonLabel,submit);
  root.replaceChildren(title,hint,form,status);
  if(delivery) root.append(check);
  let live=true,pending=false,locked=false,state='',proposalId=null;

  function paint() {
    const lang=language==='en'?'en':'da';
    const normalStates=lang==='en'
      ? {processed:'Processed in Desktop.',rejected:'Rejected in Desktop.',delivered:'Received in Desktop. Not approved.'}
      : {processed:'Behandlet i Desktop.',rejected:'Afvist i Desktop.',delivered:'Modtaget i Desktop. Ikke godkendt.'};
    const t=normal ? {...copy[lang],...normalStates} : copy[lang];
    root.hidden=!live;
    title.textContent=t.title;hint.textContent=t.hint;
    nameText.textContent=t.name;reasonText.textContent=t.reason;
    submit.textContent=t.submit;
    submit.disabled=name.disabled=reason.disabled=!live||pending||locked;
    status.textContent=t[state]||'';
    check.textContent=!proposalId?t.latest:state==='delivered'?t.checkAgain:t.check;
    check.hidden=!live||state==='processed'||state==='rejected';check.disabled=pending;
  }
  function hide() {
    live=false;name.value=reason.value='';state='';proposalId=null;paint();
  }
  async function submitForm(event) {
    event.preventDefault();
    if (!live || pending || locked) return;
    let input;
    try { input=publisherProposalInput(name.value,reason.value); }
    catch { state='invalid';paint();return; }
    pending=true;state='pending';paint();
    try {
      const result=await send('groups.publisher.propose',{...input,idempotency_key:crypto.randomUUID()});
      if(!live) return;
      if(!publisherProposalQueued(result)) throw new Error('Unconfirmed proposal');
      name.value=reason.value='';proposalId=delivery?result.proposal_id:null;state='done';
    } catch {
      // A transport failure may occur after commit. No automatic resend and
      // no second proposal with new identifiers while outcome is unknown.
      if(live) {name.value=reason.value='';locked=true;state='unknown';}
    } finally {pending=false;if(live) paint();}
  }
  async function checkReceipt() {
    if (!live || pending) return;
    const id=proposalId;
    pending=true;paint();
    try {
      const operation=normal?'groups.publisher.receipt':'groups.publisher.fixture.receipt';
      const result=await send(operation,id?{proposal_id:id}:{latest:true});
      if(!live||proposalId!==id) return;
      const states=normal
        ? {pending_desktop:'done',stored_in_desktop:'delivered',processed_in_desktop:'processed',rejected_in_desktop:'rejected'}
        : {pending_desktop:'done',stored_in_fixture_desktop:'delivered',
           processed_in_fixture_desktop:'processed',rejected_in_fixture_desktop:'rejected'};
      if(!result || Object.keys(result).length!==2) throw new Error('Unconfirmed receipt');
      if(!id && result.status==='no_proposal' && result.proposal_id===null) {state='none';return;}
      if((id?result.proposal_id!==id:!proposalUUID(result.proposal_id)) || !Object.hasOwn(states,result.status))
        throw new Error('Unconfirmed receipt');
      proposalId=result.proposal_id;
      state=states[result.status];
    } catch { if(live) state='checkError'; }
    finally { pending=false;if(live)paint(); }
  }
  if(delivery) check.addEventListener('click',checkReceipt);
  form.addEventListener('submit',submitForm);
  paint();
  return {clear:hide, setLanguage(next){if(language!==next){language=next;paint();}},
          dispose(){hide();form.removeEventListener('submit',submitForm);check.removeEventListener('click',checkReceipt);root.replaceChildren();}};
}
