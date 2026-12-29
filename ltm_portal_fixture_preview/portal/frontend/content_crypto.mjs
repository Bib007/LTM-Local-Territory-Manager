// B62 synthetic honest-client JOSE profile. The caller must independently
// authenticate the descriptor fingerprint; an edge-supplied pin is not trust.
import * as jose from 'jose';
import canonicalize from 'canonicalize';

const V1 = Object.freeze(['ltm-content-v1', '1.0.0', '/v1/content']);
const FIXTURE_V2 = Object.freeze(['ltm-content-fixture-v2', '2.0.0', '/fixture/v2/content']);
const fixtureV2Operations = new Set(('bootstrap.begin bootstrap.confirm auth.options auth.complete '+
  'auth.invitation.verify session.rotate session.logout cards.available cards.mine cards.detail '+
  'cards.s12 cards.claim loans.retain loans.return ib.entries').split(' '));
const B2P = 'browser_to_portal', P2B = 'portal_to_browser', LIMIT = 65536, TTL = 30;
const fields = 'profile contract_version origin installation_id security_epoch_id direction client_id client_signing_kid client_encryption_kid server_signing_kid server_encryption_kid sender_id recipient_id key_id session_id auth_revision endpoint operation operation_id request_id nonce_id reply_to issued_at expires_at csrf payload_sha256 payload'.split(' ');
const descriptorFields = 'profile contract_version origin installation_id security_epoch_id signing_jwk encryption_jwk signing_kid encryption_kid'.split(' ');
const uuidRE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const uuid4RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const hexRE = /^[0-9a-f]{64}$/;
const encoder = new TextEncoder(), decoder = new TextDecoder('utf-8', {fatal:true});
const deviceInvite=['auth.device.invitation.verify','auth.device.invitation.complete'];
const domain = new Set('me cards.available cards.mine cards.detail cards.s12 cards.claim loans.retain loans.return loans.physical.retain requests.status groups.mine groups.proposals groups.publisher.propose groups.publisher.fixture.receipt groups.publisher.receipt statistics.congregation ib.address.reports ib.note.requests ib.delete.requests ib.date.requests ib.cases ib.cases.mine ib.entries'.split(' '));

function require(ok) { if (!ok) throw new Error('DENIED'); }
function exact(obj, names) {
  require(obj !== null && typeof obj === 'object' && !Array.isArray(obj)
    && Object.keys(obj).length === names.length && names.every(k=>Object.hasOwn(obj,k)));
}
function canonical(obj) {
  const s = canonicalize(obj);
  require(typeof s === 'string' && encoder.encode(s).length <= LIMIT);
  return s;
}
async function digest(obj) {
  const d = await crypto.subtle.digest('SHA-256', encoder.encode(canonical(obj)));
  return Array.from(new Uint8Array(d), x=>x.toString(16).padStart(2,'0')).join('');
}
function b64raw(s, size) {
  require(typeof s === 'string' && /^[A-Za-z0-9_-]+$/.test(s));
  const b = jose.base64url.decode(s);
  require(jose.base64url.encode(b) === s && (size === undefined || b.length === size));
  return b;
}
function jwkShape(jwk) {
  exact(jwk, ['kty','crv','x','y']);
  require(jwk.kty === 'EC' && jwk.crv === 'P-256');
  b64raw(jwk.x,32); b64raw(jwk.y,32);
}
async function kid(jwk) { jwkShape(jwk); return jose.calculateJwkThumbprint(jwk,'sha256'); }
function header(token, count) {
  require(typeof token === 'string' && token.length > 0 && token.length <= LIMIT);
  const a = token.split('.'); require(a.length === count);
  const raw = decoder.decode(b64raw(a[0]));
  const h = JSON.parse(raw);
  // JOSE libraries emit compact JSON. This also rejects duplicate names.
  require(JSON.stringify(h) === raw);
  if (count === 5) {
    exact(h,['alg','enc','kid','epk']);
    require(h.alg==='ECDH-ES' && h.enc==='A256GCM' && a[1]==='');
    jwkShape(h.epk); b64raw(a[2],12); b64raw(a[3]); b64raw(a[4],16);
  } else {
    exact(h,['alg','kid']); require(h.alg==='ES256');
    b64raw(a[1]); b64raw(a[2],64);
  }
  b64raw(h.kid,32);
  return h;
}
function now() { return Math.floor(Date.now()/1000); }
function nonce() { return jose.base64url.encode(crypto.getRandomValues(new Uint8Array(32))); }
export function newIds() { return {request_id:crypto.randomUUID(),operation_id:crypto.randomUUID()}; }

// A reload can re-prove the existing authenticated transport, but may
// never bootstrap a new login or authenticate with the HttpOnly cookie alone.
// Only non-extractable WebCrypto keys and a sealed context reach IndexedDB.
// The separate tab marker is an opaque locator, not a session or credential.
const reloadMarker = 'ltm-portal-reload-v1';
const reloadTTL = 15 * 60 * 1000;
function tabReloadMarker(){
  try { return sessionStorage.getItem(reloadMarker); } catch { return null; }
}
export function clearPortalReload(){
  const id = tabReloadMarker();
  try { sessionStorage.removeItem(reloadMarker); } catch {}
  return uuid4RE.test(id??'') ? reloadCache('consume',id).catch(()=>{}) : Promise.resolve();
}
async function reloadCache(operation,id,value){
  const db = await new Promise((resolve,reject)=>{
    const req = indexedDB.open('ltm-portal-reload',1);
    let expired = false;
    const timeout=setTimeout(()=>{expired=true;reject(new Error('Unavailable'));},500);
    req.onupgradeneeded=()=>{req.result.createObjectStore('transport');};
    req.onerror=()=>{clearTimeout(timeout);reject(req.error);};
    req.onsuccess=()=>{clearTimeout(timeout);if(expired)req.result.close();else resolve(req.result);};
  });
  try {
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction('transport','readwrite'), store=tx.objectStore('transport');
      let result;
      tx.oncomplete=()=>resolve(result);
      tx.onabort=()=>reject(tx.error);
      if(operation==='save')store.put(value,'active');
      else {
        const get=store.get('active');
        get.onsuccess=()=>{
          if(get.result?.id!==id)return;
          result=get.result;
          store.delete('active');
        };
      }
    });
  } finally {db.close();}
}

export async function createContentClient(descriptor, trustedFingerprint, {reviewedTransfer=false, reviewedDeviceInvitation=false,reloadAccount=null,restore=false}={}) {
  require(typeof reviewedTransfer==='boolean' && typeof reviewedDeviceInvitation==='boolean');
  require(typeof restore==='boolean' && (reloadAccount===null ||
    (uuidRE.test(reloadAccount) && !reviewedTransfer && !reviewedDeviceInvitation)));
  require(!restore||reloadAccount!==null);
  return createPinnedClient(descriptor, trustedFingerprint, V1, reviewedTransfer, reviewedDeviceInvitation,reloadAccount,restore);
}

// Explicit offline test entry point: never infer this profile from a remote descriptor.
export async function createFixtureV2ContentClient(descriptor, trustedFingerprint) {
  const match = /^https:\/\/ltm-portal-fixture[.]test:([1-9][0-9]{3,4})$/.exec(location.origin);
  const port = match ? Number(match[1]) : 0;
  require(port >= 1024 && port <= 65535 && port !== 8787 && port !== 8788);
  return createPinnedClient(descriptor, trustedFingerprint, FIXTURE_V2);
}

async function createPinnedClient(descriptor, trustedFingerprint, spec, reviewedTransfer=false, reviewedDeviceInvitation=false,reloadAccount=null,restore=false) {
  require(reviewedTransfer===false || (reviewedTransfer===true && spec===V1));
  const [profile, version, endpoint] = spec;
  // A local, independently authenticated descriptor/fingerprint is REQUIRED.
  // This method is not a defense against modified same-origin JavaScript.
  exact(descriptor,descriptorFields);
  const d = JSON.parse(canonical(descriptor));
  require(hexRE.test(trustedFingerprint) && await digest(d) === trustedFingerprint
    && d.profile===profile && d.contract_version===version
    && d.origin===location.origin && d.origin.startsWith('https://')
    && uuidRE.test(d.installation_id) && uuidRE.test(d.security_epoch_id)
    && d.signing_kid===await kid(d.signing_jwk) && d.encryption_kid===await kid(d.encryption_jwk)
    && d.signing_kid!==d.encryption_kid);
  const serverSign = await jose.importJWK(d.signing_jwk,'ES256');
  const serverEnc = await jose.importJWK(d.encryption_jwk,'ECDH-ES');
  let record=null;
  const tabId=restore?tabReloadMarker():null;
  if(restore){
    require(uuid4RE.test(tabId??''));
    record=await reloadCache('consume',tabId);
    require(record?.id===tabId && record.account===reloadAccount &&
      record.pin===trustedFingerprint && Number.isSafeInteger(record.until) && Date.now()<record.until);
  }
  let signing = record?.signing ?? await jose.generateKeyPair('ES256'),
      encryption = record?.encryption ?? await jose.generateKeyPair('ECDH-ES');
  require(signing.privateKey.extractable === false && encryption.privateKey.extractable === false);
  const publicOnly=({kty,crv,x,y})=>({kty,crv,x,y});
  const signingJwk=publicOnly(await jose.exportJWK(signing.publicKey)),
    encryptionJwk=publicOnly(await jose.exportJWK(encryption.publicKey));
  const signingKid=await kid(signingJwk), encryptionKid=await kid(encryptionJwk);
  require(new Set([signingKid,encryptionKid,d.signing_kid,d.encryption_kid]).size===4);
  const clientId=record?.clientId ?? crypto.randomUUID(), seen=new Set();
  require(uuid4RE.test(clientId));
  let context=null, phase='new', busy=false;
  const reloadAAD=(id,until)=>encoder.encode(canonical({id,until,account:reloadAccount,
    pin:trustedFingerprint,clientId,signingKid,encryptionKid}));
  async function remember(){
    if(!reloadAccount||context?.kind!=='authenticated')return;
    try {
      const id=tabId??crypto.randomUUID(), until=Date.now()+reloadTTL;
      // Do not republish a record if the tab explicitly opted out while
      // rotating, e.g. after changing account or clearing the browser.
      if(tabId && tabReloadMarker()!==tabId)return;
      const key=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
      const iv=crypto.getRandomValues(new Uint8Array(12));
      const sealed=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:reloadAAD(id,until)},
        key,encoder.encode(canonical(context)));
      if(tabId && tabReloadMarker()!==tabId)return;
      await reloadCache('save',id,{id,until,account:reloadAccount,pin:trustedFingerprint,
        clientId,signing,encryption,key,iv,sealed});
      if(!tabId)sessionStorage.setItem(reloadMarker,id);
    } catch { /* blocked storage leaves a normal passkey login */ }
  }
  function clear() { context=null; phase='closed'; signing=null; encryption=null; seen.clear(); }
  function applyContext(result, kind) {
    require(result && result.kind===kind && uuidRE.test(result.session_id)
      && (kind==='pre_auth' ? result.auth_revision===null :
          Number.isSafeInteger(result.auth_revision) && result.auth_revision>0));
    b64raw(result.csrf,32);
    if (context) require(result.session_id!==context.session_id);
    context={session_id:result.session_id,auth_revision:result.auth_revision,csrf:result.csrf,kind};
  }
  async function exchange(operation,payload,ids,signal) {
    require(signing && encryption && phase!=='closed');
    require(spec !== FIXTURE_V2 || fixtureV2Operations.has(operation));
    exact(ids,['request_id','operation_id']);
    require(uuid4RE.test(ids.request_id) && uuid4RE.test(ids.operation_id));
    require(payload!==null && typeof payload==='object' && !Array.isArray(payload)
      && encoder.encode(canonical(payload)).length<=32768);
    // Capture once before asynchronous hashing/signing; caller mutations cannot
    // change the bytes or logical IDs after this snapshot.
    const snapshot=JSON.parse(canonical(payload));
    const issued=now(), m={profile,contract_version:version,origin:d.origin,
      installation_id:d.installation_id,security_epoch_id:d.security_epoch_id,
      direction:B2P,client_id:clientId,client_signing_kid:signingKid,client_encryption_kid:encryptionKid,
      server_signing_kid:d.signing_kid,server_encryption_kid:d.encryption_kid,
      sender_id:clientId,recipient_id:d.installation_id,key_id:signingKid,
      session_id:context?.session_id??null,auth_revision:context?.auth_revision??null,
      endpoint,operation,operation_id:ids.operation_id,request_id:ids.request_id,
      nonce_id:crypto.randomUUID(),reply_to:null,issued_at:issued,expires_at:issued+TTL,
      csrf:context?.csrf??null,payload_sha256:await digest(snapshot),payload:snapshot};
    const signed=await new jose.CompactSign(encoder.encode(canonical(m)))
      .setProtectedHeader({alg:'ES256',kid:signingKid}).sign(signing.privateKey);
    const compact=await new jose.CompactEncrypt(encoder.encode(signed))
      .setProtectedHeader({alg:'ECDH-ES',enc:'A256GCM',kid:d.encryption_kid}).encrypt(serverEnc);
    require(compact.length<=LIMIT);
    const res=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/jose'},
      body:compact,credentials:'same-origin',cache:'no-store',redirect:'error',signal});
    require(res.status===200 && res.headers.get('content-type')==='application/jose'
      && res.headers.get('cache-control')==='no-store');
    // Bound the read, not only the eventual parsed string.
    const reader=res.body.getReader(), chunks=[]; let total=0;
    try {
      while(true) { const {value,done}=await reader.read(); if(done)break;
        total+=value.byteLength; require(total<=LIMIT); chunks.push(value); }
    } finally { await reader.cancel(); }
    const raw=new Uint8Array(total); let offset=0;
    for(const chunk of chunks){raw.set(chunk,offset);offset+=chunk.length;}
    const token=decoder.decode(raw);
    require(header(token,5).kid===encryptionKid);
    const dec=await jose.compactDecrypt(token,encryption.privateKey,
      {keyManagementAlgorithms:['ECDH-ES'],contentEncryptionAlgorithms:['A256GCM']});
    const inner=decoder.decode(dec.plaintext);
    require(header(inner,3).kid===d.signing_kid);
    const verified=await jose.compactVerify(inner,serverSign,{algorithms:['ES256']});
    const text=decoder.decode(verified.payload), out=JSON.parse(text);
    exact(out,fields); require(canonical(out)===text);
    const changed=new Set(['direction','sender_id','recipient_id','key_id','reply_to','csrf',
      'nonce_id','issued_at','expires_at','payload','payload_sha256']);
    require(fields.filter(k=>!changed.has(k)).every(k=>out[k]===m[k])
      && out.direction===P2B && out.sender_id===d.installation_id && out.recipient_id===clientId
      && out.key_id===d.signing_kid && out.csrf===null && out.reply_to===await digest(m)
      && uuid4RE.test(out.nonce_id) && !seen.has(out.nonce_id)
      && Number.isSafeInteger(out.issued_at) && Number.isSafeInteger(out.expires_at)
      && out.issued_at>0 && out.issued_at<=now() && now()<out.expires_at
      && out.expires_at>out.issued_at && out.expires_at-out.issued_at<=TTL
      && out.payload!==null && typeof out.payload==='object' && !Array.isArray(out.payload)
      && encoder.encode(canonical(out.payload)).length<=32768
      && out.payload_sha256===await digest(out.payload));
    // The final payload digest is asynchronous; expiry may cross while waiting.
    const checked=now();
    require(out.issued_at<=checked && checked<out.expires_at);
    require(seen.size<100000); seen.add(out.nonce_id);
    return out.payload;
  }
  if(restore){
    try {
      require(record.key.extractable===false && record.key.algorithm.name==='AES-GCM');
      const raw=await crypto.subtle.decrypt({name:'AES-GCM',iv:record.iv,
        additionalData:reloadAAD(tabId,record.until)},record.key,record.sealed);
      const old=JSON.parse(decoder.decode(raw));
      exact(old,['session_id','auth_revision','csrf','kind']);
      applyContext(old,'authenticated');
      // Deliberately do not fall back to bootstrap after a failed rotation.
      // The server rechecks live access, cookie, client binding and expiry.
      const out=await exchange('session.rotate',{},newIds(),AbortSignal.timeout(5000));
      exact(out,['session_id','auth_revision','csrf','kind']);
      applyContext(out,'authenticated');
      phase='ready';
      await remember();
    } catch {clear();throw new Error('DENIED');}
  }
  return Object.freeze({
    async bootstrap() {
      require(phase==='new' && !busy); busy=true;
      try {
        const challenge=nonce();
        const response=await exchange('bootstrap.begin',
          {signing_jwk:signingJwk,encryption_jwk:encryptionJwk,client_challenge:challenge},newIds());
        exact(response,['session_id','auth_revision','kind','csrf','client_challenge','server_challenge']);
        require(response.client_challenge===challenge); b64raw(response.server_challenge,32);
        applyContext(response,'pre_auth');
        const confirmation=await exchange('bootstrap.confirm',{server_challenge:response.server_challenge},newIds());
        exact(confirmation,['confirmed']);require(confirmation.confirmed===true);
        phase='ready';
      } catch (_) { clear(); throw new Error('DENIED'); } finally {busy=false;}
    },
    async send(operation,payload={},ids=newIds(),signal=undefined) {
      require(phase==='ready' && !busy && context);
      // Explicit reads may be cancelled, never authentication or mutations.
      require(signal===undefined || (['cards.mine','cards.detail','cards.available','ib.entries','ib.cases.mine','cards.s12'].includes(operation)
                                    && signal instanceof AbortSignal));
      const kind=context.kind;
      require(operation==='session.logout'
        || (kind==='authenticated' && (domain.has(operation)||operation==='session.rotate'))
        || (kind==='authenticated' && spec===V1 && ['passkeys.mine','passkeys.rename','passkeys.remove'].includes(operation))
        || (kind!=='authenticated' && (operation==='auth.options'||operation==='auth.complete'))
        || (kind==='pre_auth' && ['auth.recover','auth.invitation.verify'].includes(operation))
        || (kind==='pre_auth' && reviewedTransfer && spec===V1
          && ['auth.transfer.redeem','auth.transfer.register'].includes(operation))
        || (kind==='pre_auth' && reviewedDeviceInvitation && spec===V1 && deviceInvite.includes(operation)));
      busy=true;
      if(reloadAccount && ['session.logout','passkeys.remove'].includes(operation))void clearPortalReload();
      const transition=['auth.complete','auth.recover','auth.invitation.verify','session.rotate','session.logout',
        'auth.transfer.redeem','auth.transfer.register',...deviceInvite].includes(operation);
      try {
        const out=await exchange(operation,payload,ids,signal);
        if(out.status==='rejected')return out;
        if(operation==='auth.complete'||operation==='session.rotate') {
          exact(out,['session_id','auth_revision','kind','csrf']);applyContext(out,'authenticated');
          await remember();
        } else if(operation==='auth.recover'||operation==='auth.invitation.verify') {
          exact(out,['session_id','auth_revision','kind','csrf']);applyContext(out,'recovery_only');
        } else if(operation==='passkeys.remove') {
          exact(out,['removed','closed']);require(out.removed===true&&out.closed===true);clear();
        } else if(operation==='session.logout') {
          exact(out,['closed']);require(out.closed===true);clear();
        }
        return out;
      } catch (_) { if(transition)clear();throw new Error('UNKNOWN_OUTCOME'); }
      finally {busy=false;}
    },
    discard() { require(!busy);clear(); }
  });
}
