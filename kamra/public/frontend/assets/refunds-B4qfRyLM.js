function u(n,r){return r>0?n>0&&r>=n-.005?"full":"partly":null}function o(n,r,t,i){if(n==="amount"){const e=Number(i);return e>0?{kind:n,amount:e}:null}if(n==="whole")return{kind:n,lines:Object.keys(t).filter(e=>t[e]).map(e=>({row:e,qty:0,back_to_stock:1}))};const a=Object.entries(r).filter(([,e])=>Number(e)>0).map(([e,l])=>({row:e,qty:Number(l),back_to_stock:t[e]?1:0}));return a.length?{kind:n,lines:a}:null}function c(n,r,t){const i={supervisor:null,supervisor_pin:null};return n.can_approve?n.pin_required?n.has_pin?{ask:"own-pin",ready:!!t,args:{supervisor:null,supervisor_pin:t||null}}:{ask:"set-pin",ready:!1,args:i}:{ask:"nothing",ready:!0,args:i}:{ask:"supervisor",ready:!!r&&!!t,args:{supervisor:r||null,supervisor_pin:t||null}}}function p(n,r,t,i){return n!=="nothing"?"pay":(r==null?void 0:r.what)!==t?"ask":i-r.at<600?"ignore":"pay"}function v(){var r,t;const n=()=>Math.random().toString(36).slice(2,10);return((t=(r=globalThis.crypto)==null?void 0:r.randomUUID)==null?void 0:t.call(r))??`${Date.now().toString(36)}-${n()}${n()}`}const s=n=>String(n??"").replace(/[&<>"]/g,r=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"})[r]);function _(n){const r=(t,i)=>`<div class="row"><span>${s(t)}</span><span>${s(i)}</span></div>`;return`
    <div class="c brand">${s(n.outlet)}</div>
    <div class="box"><div class="cap">${s(n.title)} ${s(n.bill)}</div><div class="big">${s(n.total)}</div></div>
    <div class="sm">${s(n.when)}</div>
    <div class="hr"></div>
    ${n.lines.map(t=>r(`${t.qty} x ${t.name}`,t.amount)).join("")}
    ${n.lines.length?'<div class="hr"></div>':""}
    ${n.rows.map(([t,i])=>r(t,i)).join("")}
    <div style="margin-top:28px" class="sm">${s(n.sign)} ______________</div>
  `}export{o as a,p as b,_ as c,u as d,v as n,c as r};
