function u(n,t,r=.005){return t>0?n>0&&t>=n-r?"full":"partly":null}function o(n,t,r,i){if(n==="amount"){const e=Number(i);return e>0?{kind:n,amount:e}:null}if(n==="whole")return{kind:n,lines:Object.keys(r).filter(e=>r[e]).map(e=>({row:e,qty:0,back_to_stock:1}))};const a=Object.entries(t).filter(([,e])=>Number(e)>0).map(([e,l])=>({row:e,qty:Number(l),back_to_stock:r[e]?1:0}));return a.length?{kind:n,lines:a}:null}function c(n,t,r){const i={supervisor:null,supervisor_pin:null};return n.can_approve?n.pin_required?n.has_pin?{ask:"own-pin",ready:!!r,args:{supervisor:null,supervisor_pin:r||null}}:{ask:"set-pin",ready:!1,args:i}:{ask:"nothing",ready:!0,args:i}:{ask:"supervisor",ready:!!t&&!!r,args:{supervisor:t||null,supervisor_pin:r||null}}}function p(n,t,r,i){return n!=="nothing"?"pay":(t==null?void 0:t.what)!==r?"ask":i-t.at<600?"ignore":"pay"}function v(){var t,r;const n=()=>Math.random().toString(36).slice(2,10);return((r=(t=globalThis.crypto)==null?void 0:t.randomUUID)==null?void 0:r.call(t))??`${Date.now().toString(36)}-${n()}${n()}`}const s=n=>String(n??"").replace(/[&<>"]/g,t=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"})[t]);function _(n){const t=(r,i)=>`<div class="row"><span>${s(r)}</span><span>${s(i)}</span></div>`;return`
    <div class="c brand">${s(n.outlet)}</div>
    <div class="box"><div class="cap">${s(n.title)} ${s(n.bill)}</div><div class="big">${s(n.total)}</div></div>
    <div class="sm">${s(n.when)}</div>
    <div class="hr"></div>
    ${n.lines.map(r=>t(`${r.qty} x ${r.name}`,r.amount)).join("")}
    ${n.lines.length?'<div class="hr"></div>':""}
    ${n.rows.map(([r,i])=>t(r,i)).join("")}
    <div style="margin-top:28px" class="sm">${s(n.sign)} ______________</div>
  `}export{o as a,p as b,u as c,_ as d,v as n,c as r};
