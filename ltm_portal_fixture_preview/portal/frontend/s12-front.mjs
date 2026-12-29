// Display only the static drawing commands approved by C17 (portal/s12_pdf.py).
// Never pass a PDF to a browser plugin, file URL, parser or external viewer.
export async function renderS12Front(asset) {
  function check(ok) { if(!ok) throw new Error('Unconfirmed S-12'); }
  check(asset && Object.keys(asset).sort().join(',')===
    'asset_id,asset_revision,byte_length,content_b64,content_sha256,media_type');
  check(asset.media_type==='application/pdf' && typeof asset.content_b64==='string' &&
    asset.content_b64.length<=2796204 && Number.isSafeInteger(asset.asset_revision) &&
    asset.asset_revision>0 && typeof asset.asset_id==='string' &&
    /^[a-f0-9-]{36}$/.test(asset.asset_id));
  const raw=atob(asset.content_b64);
  check(raw.length===asset.byte_length && raw.length<=2097152 && btoa(raw)===asset.content_b64);
  const bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
  check(Array.from(digest,n=>n.toString(16).padStart(2,'0')).join('')===asset.content_sha256);
  const page=/\/MediaBox \[0 0 ([1-9]\d{0,3}) ([1-9]\d{0,3})\]/.exec(raw.slice(0,1024));
  const stream=/5 0 obj\n<< \/Length ([1-9]\d{0,6}) >>\nstream\n/.exec(raw.slice(0,1024));
  check(page && stream && raw.startsWith('%PDF-1.4\n') && raw.endsWith('%%EOF\n'));
  const [width,height]=page.slice(1).map(Number);
  check(width<=2000 && height<=2000);
  const start=stream.index+stream[0].length, end=start+Number(stream[1]);
  check(raw.startsWith('\nendstream\nendobj\nxref\n',end-1));
  const lines=raw.slice(start,end-1).split('\n');
  check(lines.length<=10000);
  const canvas=document.createElement('canvas');
  canvas.width=2*width;canvas.height=2*height;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle='black';ctx.setTransform(2,0,0,-2,0,2*height);
  let path=false;
  for(const line of lines) {
    check(line.length<=512);
    const text=/^BT \/F1 (\S+) Tf (\S+) (\S+) Td \(([ -~]{1,240})\) Tj ET$/.exec(line);
    const parts=text?text.slice(1,4):line.split(' ');
    const op=text?'text':parts.pop();
    check(parts.every(n=>/^-?(?:0|[1-9]\d{0,3})(?:\.\d{1,3})?$/.test(n)));
    const args=parts.map(Number), [a,b,c,d]=args;
    if(op==='text' && !path && a>=1 && a<=96) {
      ctx.save();ctx.scale(1,-1);ctx.font=a+'px Helvetica, Arial, sans-serif';
      ctx.fillText(text[4],b,-c);ctx.restore();
    } else if(op==='m' && args.length===2) {ctx.moveTo(a,b);path=true;}
    else if(op==='l' && path && args.length===2) ctx.lineTo(a,b);
    else if(op==='re' && args.length===4) {ctx.rect(a,b,c,d);path=true;}
    else if(op==='h' && path && !args.length) ctx.closePath();
    else if((op==='S'||op==='f') && path && !args.length) {
      if(op==='S') ctx.stroke(); else ctx.fill();
      ctx.beginPath();path=false;
    } else if(op==='w' && !path && args.length===1 && a>0 && a<=20) ctx.lineWidth=a;
    else if((op==='rg'||op==='RG') && !path && args.length===3 && args.every(x=>x>=0&&x<=1))
      ctx[op==='rg'?'fillStyle':'strokeStyle']='rgb('+args.map(x=>Math.round(x*255)).join(',')+')';
    else check(false);
  }
  check(!path);
  return canvas;
}
