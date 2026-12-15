"""The /docs page: documentation you can try out in the browser, with NOTHING loaded from the internet.

FastAPI's usual /docs (Swagger UI) downloads its JavaScript from a public CDN every time it opens.
That breaks the ground rule "only LLM API calls leave the machine", so this small page is used
instead. It reads /openapi.json (the API's own description) and lets you send real requests with
your token. The token is kept only in this browser tab (sessionStorage).
"""

DOCS_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Local Assistant API</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
 header{background:#1d2330;color:#fff;padding:14px 24px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
 header h1{font-size:18px;margin:0;font-weight:600} header input{width:320px;padding:6px}
 main{max-width:1100px;margin:0 auto;padding:16px 24px}
 .tag{margin:18px 0 6px;font-size:15px;text-transform:uppercase;letter-spacing:.05em;color:#556}
 details{background:#fff;border:1px solid #dde1e7;border-radius:6px;margin:6px 0}
 summary{padding:8px 12px;cursor:pointer;display:flex;gap:10px;align-items:center}
 .m{font:600 12px monospace;padding:2px 6px;border-radius:4px;color:#fff;min-width:52px;text-align:center}
 .GET{background:#2f7d4f}.POST{background:#2a62b8}.PATCH{background:#9a6b00}.PUT{background:#7a4fb3}.DELETE{background:#b23a3a}
 code{font-size:13px} .body{padding:8px 14px 14px;border-top:1px solid #eef0f3}
 label{display:block;font-size:12px;color:#556;margin-top:8px} input,textarea{font:13px monospace;width:100%;box-sizing:border-box;padding:5px}
 textarea{min-height:110px} button{margin-top:10px;padding:6px 14px;cursor:pointer}
 pre{background:#11151c;color:#d7e0ea;padding:10px;border-radius:5px;overflow:auto;max-height:420px;white-space:pre-wrap}
 .note{font-size:13px;color:#556}
</style></head><body>
<header><h1>Local Assistant API</h1>
 <label style="color:#cfd6e0;margin:0">Token <input id="token" type="password" placeholder="ASSISTANT_API_TOKEN from .env"></label>
 <span class="note" style="color:#cfd6e0">Everything runs on this computer. <a style="color:#9cc3ff" href="/openapi.json">openapi.json</a></span>
</header>
<main><p class="note">Changing a record needs the <code>If-Match</code> header (the ETag from reading it).
Add an <code>Idempotency-Key</code> to make a retry safe. /api/v1 is deprecated; use /api/v2.</p>
<div id="ops">Loading…</div></main>
<script>
const tokenBox=document.getElementById('token');
tokenBox.value=sessionStorage.getItem('assistantToken')||'';
tokenBox.addEventListener('input',()=>sessionStorage.setItem('assistantToken',tokenBox.value));
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function example(schema,spec,depth=0){
  if(!schema||depth>4)return null;
  if(schema.$ref)return example(spec.components.schemas[schema.$ref.split('/').pop()],spec,depth+1);
  if(schema.anyOf)return example(schema.anyOf.find(s=>s.type!=='null')||schema.anyOf[0],spec,depth+1);
  if(schema.default!==undefined)return schema.default;
  if(schema.type==='object'||schema.properties){const o={};for(const[k,v]of Object.entries(schema.properties||{})){if((schema.required||[]).includes(k))o[k]=example(v,spec,depth+1)}return o}
  if(schema.type==='array')return [];
  if(schema.format==='date-time')return new Date().toISOString();
  return {string:'',integer:0,number:0,boolean:false}[schema.type]??null;
}
fetch('/openapi.json').then(r=>r.json()).then(spec=>{
  const byTag={};
  for(const[path,ops]of Object.entries(spec.paths))for(const[method,op]of Object.entries(ops)){
    const tag=(op.tags||['other'])[0];(byTag[tag]=byTag[tag]||[]).push({path,method:method.toUpperCase(),op});}
  const root=document.getElementById('ops');root.innerHTML='';
  for(const[tag,list]of Object.entries(byTag)){
    const h=document.createElement('div');h.className='tag';h.textContent=tag;root.appendChild(h);
    for(const{path,method,op}of list){
      const d=document.createElement('details');const params=op.parameters||[];
      const bodySchema=op.requestBody&&op.requestBody.content['application/json'].schema;
      d.innerHTML=`<summary><span class="m ${method}">${method}</span><code>${esc(path)}</code><span class="note">${esc(op.summary||'')}</span></summary>
       <div class="body">${params.map(p=>`<label>${esc(p.in)}: ${esc(p.name)}${p.required?' *':''} <span class="note">${esc(p.description||'')}</span></label><input data-in="${esc(p.in)}" data-name="${esc(p.name)}">`).join('')}
       ${bodySchema?`<label>JSON body</label><textarea>${esc(JSON.stringify(example(bodySchema,spec),null,2))}</textarea>`:''}
       <button>Send</button><pre hidden></pre></div>`;
      d.querySelector('button').onclick=async()=>{
        let url=path;const q=new URLSearchParams();const headers={'Authorization':'Bearer '+tokenBox.value};
        for(const i of d.querySelectorAll('input[data-in]')){if(!i.value)continue;
          if(i.dataset.in==='path')url=url.replace('{'+i.dataset.name+'}',encodeURIComponent(i.value));
          else if(i.dataset.in==='query')q.append(i.dataset.name,i.value);else if(i.dataset.in==='header')headers[i.dataset.name]=i.value;}
        const opts={method,headers};const ta=d.querySelector('textarea');
        if(ta){opts.body=ta.value;headers['Content-Type']='application/json';}
        const out=d.querySelector('pre');out.hidden=false;
        try{const r=await fetch(url+(q.toString()?'?'+q:''),opts);const text=await r.text();let shown=text;
          try{shown=JSON.stringify(JSON.parse(text),null,2)}catch(e){}
          const keep=['etag','location','retry-after','deprecation','sunset','x-request-id','idempotent-replayed'];
          const hs=[...r.headers].filter(([k])=>keep.includes(k)).map(([k,v])=>k+': '+v).join('\n');
          out.textContent=r.status+' '+r.statusText+'\n'+hs+'\n\n'+shown;}catch(e){out.textContent='Request failed: '+e}
      };root.appendChild(d);}}
}).catch(e=>{document.getElementById('ops').textContent='Could not load /openapi.json: '+e});
</script></body></html>"""

# Only this page's own inline code may run, and it may only talk to this server.
DOCS_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'")
