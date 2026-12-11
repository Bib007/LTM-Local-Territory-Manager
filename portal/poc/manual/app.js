import * as jose from "/jose/index.js";
const $ = id => document.getElementById(id);
const show = (id, value) => { $(id).textContent = value; };
const encoder = new TextEncoder(), decoder = new TextDecoder();
let CANARY;
let gate = "", trusted = null, session = "", bs, be, last, busy = false;
let responseSeen = new Set();
const secure = location.protocol === "https:" && window.isSecureContext;
const wa = !!window.PublicKeyCredential && !!navigator.credentials;
show("https", secure ? "Sikker kontekst" : "Ikke sikker");
show("webauthn", wa ? "API tilgængelig" : "Ikke tilgængelig");

const hex = data => Array.from(new Uint8Array(data), b => b.toString(16).padStart(2, "0")).join("");
const rand = () => hex(crypto.getRandomValues(new Uint8Array(16)));
function newCanary() { CANARY = "LTM_A61_SYNTHETIC_"+rand(); show("sample",CANARY); }
newCanary();
const b64 = a => btoa(String.fromCharCode(...new Uint8Array(a))).replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");
const dec = s => Uint8Array.from(atob(s.replaceAll("-","+").replaceAll("_","/").padEnd(Math.ceil(s.length/4)*4,"=")), x=>x.charCodeAt(0));
// Canonical encoding for this closed synthetic fixture: ASCII field names, strings,
// arrays and objects only. No generic JCS implementation or arbitrary payload input.
function canonical(x) {
  if (typeof x === "string") return JSON.stringify(x);
  if (Array.isArray(x)) return "["+x.map(canonical).join(",")+"]";
  if (x && typeof x === "object") return "{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canonical(x[k])).join(",")+"}";
  throw Error("Unsupported fixture value");
}
const hash = async x => hex(await crypto.subtle.digest("SHA-256", encoder.encode(canonical(x))));
const ctx = (direction, id) => ({profile:"jose-poc-v1",contract_version:"1.0.0",
  installation_id:"synthetic-installation",security_epoch_id:"synthetic-epoch",
  sender_id:direction==="browser_to_portal"?"B":"P",recipient_id:direction==="browser_to_portal"?"P":"B",
  direction,session_id:id,endpoint:"/exchange",key_id:"sig-1"});
const unix = () => Math.floor(Date.now()/1000);
function controls() {
  $("connect").disabled = busy || !secure || !wa || !!session;
  for (const id of ["register","login"]) $(id).disabled = busy || !trusted || !!session;
  for (const id of ["logout","send","tamper","wrong"]) $(id).disabled = busy || !session;
  $("replay").disabled = busy || !session || !last;
  for (const id of ["inspect","reset"]) $(id).disabled = busy || !trusted;
}
function clearSession() {
  session=""; bs=be=last=undefined; responseSeen.clear();
  show("auth","Logget ud"); show("crypto",trusted?"Fingerprint verificeret; ingen session":"Ikke verificeret");
}
async function post(path, body={}, raw=false) {
  return fetch(path,{method:"POST",cache:"no-store",credentials:"omit",
    headers:{"Content-Type":raw?"application/jose":"application/json","X-A61-Gate":gate,
      ...(session?{"X-A61-Session":session}:{})},body:raw?body:JSON.stringify(body)});
}
async function json(path, data) {
  const res=await post(path,data);
  if (!res.ok) throw Error("Afvist af testserver");
  return res.json();
}
function click(id, fn) {
  $(id).addEventListener("click",async()=>{
    if (busy) return;
    busy=true; controls(); show("notice","");
    try { await fn(); }
    catch(e) { show("notice","Test ikke gennemført: "+(e.name==="NotAllowedError"?"Passkey annulleret eller ikke tilgængelig":e.message)); }
    finally {busy=false;controls();}
  });
}
function publicOnly(k) {return {kty:k.kty,crv:k.crv,x:k.x,y:k.y};}
function serialize(cred) {
  if (typeof cred.toJSON==="function") return cred.toJSON();
  const r=cred.response, response={clientDataJSON:b64(r.clientDataJSON)};
  if (r.attestationObject) {
    response.attestationObject=b64(r.attestationObject);
    if (r.getTransports) response.transports=r.getTransports();
  } else {
    response.authenticatorData=b64(r.authenticatorData); response.signature=b64(r.signature);
    response.userHandle=r.userHandle?b64(r.userHandle):null;
  }
  return {id:cred.id,rawId:b64(cred.rawId),type:cred.type,response,clientExtensionResults:cred.getClientExtensionResults()};
}
function exact(a,b) { return canonical(a)===canonical(b); }
async function open(token, id) {
  const d=await jose.compactDecrypt(token,be.privateKey,{keyManagementAlgorithms:["ECDH-ES"],contentEncryptionAlgorithms:["A256GCM"]});
  const h=d.protectedHeader;
  if (Object.keys(h).sort().join()!=="alg,enc,epk,kid" || h.kid!=="enc-1" ||
      !h.epk || h.epk.crv!=="P-256" || Object.keys(h.epk).sort().join()!=="crv,kty,x,y") throw Error("Ugyldig JWE-header");
  const v=await jose.compactVerify(d.plaintext,trusted.sig,{algorithms:["ES256"]});
  if (!exact(v.protectedHeader,{alg:"ES256",kid:"sig-1"})) throw Error("Ugyldig signaturheader");
  const obj=JSON.parse(decoder.decode(v.payload)), expected=ctx("portal_to_browser",id);
  const fields=[...Object.keys(expected),"request_id","operation_id","issued_at","expires_at","nonce_id","payload_sha256","payload"].sort();
  if (Object.keys(obj).sort().join()!==fields.join() || Object.entries(expected).some(([k,v])=>obj[k]!==v) ||
      !Number.isInteger(obj.issued_at) || !Number.isInteger(obj.expires_at) ||
      obj.issued_at>unix() || obj.expires_at<=unix() || obj.expires_at-obj.issued_at>30 ||
      obj.expires_at<=obj.issued_at || obj.payload_sha256!==await hash(obj.payload) ||
      ["request_id","operation_id","nonce_id"].some(k=>typeof obj[k]!=="string"||!obj[k])) throw Error("Ugyldig signeret kontekst");
  if (responseSeen.has(obj.nonce_id)||responseSeen.has(obj.request_id)) throw Error("Replay af svar");
  responseSeen.add(obj.nonce_id);responseSeen.add(obj.request_id);
  return obj;
}
async function envelope(recipient=trusted.enc) {
  const t=unix(), payload={message:CANARY};
  const obj={...ctx("browser_to_portal",session),request_id:rand(),operation_id:rand(),nonce_id:rand(),
    issued_at:t,expires_at:t+30,payload_sha256:await hash(payload),payload};
  const signed=await new jose.CompactSign(encoder.encode(JSON.stringify(obj)))
    .setProtectedHeader({alg:"ES256",kid:"sig-1"}).sign(bs.privateKey);
  const token=await new jose.CompactEncrypt(encoder.encode(signed))
    .setProtectedHeader({alg:"ECDH-ES",enc:"A256GCM",kid:"enc-1"}).encrypt(recipient);
  return {token,id:obj.request_id};
}
click("connect",async()=>{
  clearSession();trusted=null;gate=$("gate").value.trim();
  show("connection","Ikke verificeret");show("crypto","Ikke verificeret");
  const expected=$("pin").value.trim().toLowerCase();
  if (!/^[a-f0-9]{64}$/.test(expected)) throw Error("Indtast fingerprint fra terminalen");
  const keys=await json("/keys",{});
  if (await hash(keys)!==expected) {gate="";throw Error("Fingerprint matcher ikke");}
  trusted={sig:await jose.importJWK(keys.sig,"ES256"),enc:await jose.importJWK(keys.enc,"ECDH-ES")};
  $("gate").value="";$("pin").value="";
  show("connection","Verificeret HTTPS");show("crypto","Fingerprint verificeret; ingen session");
});
click("register",async()=>{
  const opt=await json("/register/options",{});
  if (opt.rp!==location.hostname) throw Error("RP-ID matcher ikke");
  const cred=await navigator.credentials.create({publicKey:{challenge:dec(opt.challenge),
    rp:{name:"LTM A61 TEST ONLY",id:opt.rp},user:{id:dec(opt.account),name:"a61-test-"+opt.account.slice(0,8),displayName:"LTM A61 syntetisk test"},
    pubKeyCredParams:[{type:"public-key",alg:-7}],authenticatorSelection:{residentKey:"required",userVerification:"required"},
    attestation:"none",timeout:60000}});
  await json("/register/complete",{ticket:opt.ticket,credential:serialize(cred)});
  show("identity","Test-passkey registreret");
});
click("login",async()=>{
  clearSession();
  bs=await jose.generateKeyPair("ES256");be=await jose.generateKeyPair("ECDH-ES");
  if(bs.privateKey.extractable||be.privateKey.extractable) throw Error("Eksportérbare private nøgler");
  const keys=[publicOnly(await jose.exportJWK(bs.publicKey)),publicOnly(await jose.exportJWK(be.publicKey))];
  const opt=await json("/login/options",{keys});
  const checked=await open(opt.envelope,opt.ticket);
  if (!exact(checked.payload.browser_keys,keys)) throw Error("Browsernøgler matcher ikke");
  const cred=await navigator.credentials.get({publicKey:{challenge:dec(checked.payload.challenge),
    rpId:location.hostname,userVerification:"required",timeout:60000}});
  const result=await json("/login/complete",{ticket:opt.ticket,credential:serialize(cred)});
  session=result.session;show("auth","Passkey verificeret");show("crypto","Nøgler bundet til test-login");
});
click("logout",async()=>{
  try {await json("/logout",{});}
  finally {clearSession();show("result","Logget ud lokalt");}
});
click("send",async()=>{
  const req=await envelope(), res=await post("/exchange",req.token,true);
  if (!res.ok) throw Error("Krypteret request afvist");
  const reply=await open(await res.text(),session);
  if (!exact(reply.payload,{echo:CANARY,request_id:req.id})) throw Error("Svar matcher ikke request");
  last=req.token;show("result","Verificeret krypteret svar: "+reply.payload.echo);
  show("crypto","JWS + JWE verificeret begge retninger");
});
async function negative(token,label) {
  const res=await post("/exchange",token,true);
  if (res.status!==400 || await res.text()!=="DENIED") throw Error(label+": forventet generisk afvisning udeblev");
  show("result",label+": korrekt afvist (DENIED)");
}
click("tamper",async()=>{
  const req=await envelope(), parts=req.token.split(".");
  parts[4]=(parts[4][0]==="A"?"B":"A")+parts[4].slice(1);
  await negative(parts.join("."),"Manipulation");
});
click("wrong",async()=>{
  const other=await jose.generateKeyPair("ECDH-ES");
  await negative((await envelope(other.publicKey)).token,"Forkert nøgle");
});
click("replay",()=>negative(last,"Replay"));
click("inspect",async()=>{
  const {captures}=await json("/inspect",{});
  show("capture",JSON.stringify(captures,null,2));
  if (!captures.length) return show("visibility","Ingen exchange-observationer");
  const absent=captures.every(c=>!c.request.includes(CANARY)&&!c.response.includes(CANARY));
  const success=captures.some(c=>c.status===200&&c.request.split(".").length===5&&c.response.split(".").length===5);
  show("visibility",absent&&success?"Syntetisk klartekst ikke fundet i observerede exchange-bodies":
    absent?"Ingen klartekst fundet; endnu ingen vellykket exchange i journalen":"ADVARSEL: klartekst fundet");
});
click("reset",async()=>{
  if ($("confirm").value!=="RESET SYNTHETIC") throw Error("Skriv bekræftelsesteksten");
  await json("/reset",{confirm:"RESET SYNTHETIC"});clearSession();$("confirm").value="";
  show("identity","Testdata nulstillet");show("result","Ingen test udført");show("capture","Ingen observation endnu");
  show("visibility","");newCanary();show("notice","Testdata nulstillet. Slet også test-passkeys manuelt på enhederne.");
});
controls();
