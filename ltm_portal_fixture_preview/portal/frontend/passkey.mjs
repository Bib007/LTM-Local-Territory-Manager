// Explicit B12 helper for the existing verified B62 content client.
// No standalone fetch, storage, OTP login, or non-WebAuthn fallback.
function decode(value) {
  if(typeof value!=='string'||!/^[A-Za-z0-9_-]+$/.test(value))throw new Error('DENIED');
  const bytes=Uint8Array.from(atob(value.replace(/-/g,'+').replace(/_/g,'/').padEnd(Math.ceil(value.length/4)*4,'=')),x=>x.charCodeAt(0));
  return bytes;
}
function encode(value) {
  return btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
}
function descriptors(items) {
  return items.map(x=>({...x,id:decode(x.id)}));
}
export async function collectPasskey(options) {
  if(!globalThis.isSecureContext||!globalThis.PublicKeyCredential||!navigator.credentials)
    throw new Error('WEBAUTHN_UNAVAILABLE');
  if(!options||!['registration','authentication'].includes(options.kind)||!options.publicKey)
    throw new Error('DENIED');
  const publicKey={...options.publicKey,challenge:decode(options.publicKey.challenge)};
  let credential;
  if(options.kind==='registration') {
    publicKey.user={...publicKey.user,id:decode(publicKey.user.id)};
    publicKey.excludeCredentials=descriptors(publicKey.excludeCredentials);
    credential=await navigator.credentials.create({publicKey});
  } else {
    publicKey.allowCredentials=descriptors(publicKey.allowCredentials);
    credential=await navigator.credentials.get({publicKey});
  }
  if(!credential)throw new Error('DENIED');
  if(typeof credential.toJSON==='function')return credential.toJSON();
  // Older compatible mobile browsers may lack toJSON. Binary fields are
  // serialized explicitly; user verification is enforced server side.
  const r=credential.response;
  const response={clientDataJSON:encode(r.clientDataJSON)};
  if(options.kind==='registration')response.attestationObject=encode(r.attestationObject);
  else Object.assign(response,{authenticatorData:encode(r.authenticatorData),
    signature:encode(r.signature),userHandle:r.userHandle===null?null:encode(r.userHandle)});
  return {id:credential.id,rawId:encode(credential.rawId),type:credential.type,response,
    clientExtensionResults:{}};
}
export async function usePasskey(client,account_id) {
  const options=await client.send('auth.options',{account_id});
  if(options.status==='rejected')return options;
  return client.send('auth.complete',{credential:await collectPasskey(options)});
}
