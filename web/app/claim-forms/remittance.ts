// The insurer's reply to a claim: what it paid on each line and why not the rest.
// Each insurer sends its own layout. All are built from the same claim-line records.
import { reasons, type Line } from "./dispute";
import type { ClaimFormData } from "./templates";

const escape=(value:unknown)=>String(value).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]!));
const money=(cents:number)=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);

type Row={cpt:string;service:string;units:number;billed:string;patient:string;paid:string;carc:string;reason:string};
type Reply={payer:string;box:string;city:string;lab:string;labAddress:string;npi:string;claim:string;patient:string;member:string;group:string;dos:string;
  status:string;billed:string;owed:string;paid:string;rows:Row[]};

const page=(css:string,body:string)=>`<!doctype html><meta charset="utf-8"><style>
  *{box-sizing:border-box}body{margin:0;background:#fff;color:#16181d;font:12px/1.5 Helvetica,Arial,sans-serif}
  main{max-width:816px;margin:0 auto;padding:34px 36px}table{width:100%;border-collapse:collapse}th,td{text-align:left;vertical-align:top;padding:7px 6px}
  .n{text-align:right;white-space:nowrap}.denied{color:#a11212;font-weight:bold}small{display:block;font-size:9.5px;text-transform:uppercase;letter-spacing:.06em;color:#5b6270}
  ${css}</style><main>${body}</main>`;
const paid=(value:string)=>value==="Denied"?`<span class="denied">Denied</span>`:value;
const why=(row:Row)=>row.carc?`CARC ${row.carc}${row.reason?": "+row.reason:""}`:"—";
const fact=(label:string,value:string)=>`<div><small>${label}</small>${value}</div>`;

// Golden State: boxed totals above the line detail.
const goldenState=(r:Reply)=>page(`
  header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid #222;padding-bottom:10px}header strong{font-size:18px}
  .facts{display:grid;grid-template-columns:repeat(3,1fr);gap:8px 14px;margin:16px 0}.sum{display:grid;grid-template-columns:repeat(3,1fr);border:1px solid #999;margin-bottom:18px}
  .sum div{padding:8px 12px}.sum div+div{border-left:1px solid #999}.sum b{font-size:16px}th{background:#f0f0f0;border-bottom:1px solid #999;font-size:10px;text-transform:uppercase}td{border-bottom:1px solid #ddd}`,`
  <header><div><strong>${r.payer}</strong><br>PO Box ${r.box}, ${r.city}</div><div class="n"><b>EXPLANATION OF PAYMENT</b><br>${r.status}</div></header>
  <div class="facts">${fact("Provider",r.lab)}${fact("NPI",r.npi)}${fact("Claim",r.claim)}${fact("Member",r.patient)}${fact("Member ID",r.member)}${fact("Service date",r.dos)}</div>
  <div class="sum"><div><small>Total billed</small><b>${r.billed}</b></div><div><small>Patient responsibility</small><b>${r.owed}</b></div><div><small>Plan paid</small><b>${r.paid}</b></div></div>
  <table><tr><th>Code</th><th>Service</th><th class="n">Billed</th><th class="n">Patient</th><th class="n">Paid</th><th>Adjustment</th></tr>
  ${r.rows.map(x=>`<tr><td>${x.cpt}</td><td>${x.service}</td><td class="n">${x.billed}</td><td class="n">${x.patient}</td><td class="n">${paid(x.paid)}</td><td>${why(x)}</td></tr>`).join("")}</table>`);

// Pacific Shield: a letter with a payment stub underneath.
const pacificShield=(r:Reply)=>page(`
  body{font-family:Georgia,"Times New Roman",serif}h1{font-size:20px;margin:0;font-weight:normal}.rule{border-top:1px solid #222;margin:10px 0 18px}
  th{border-bottom:1px solid #222;font-size:11px}td{border-bottom:1px solid #ddd}tfoot td{font-weight:bold;border-top:1px solid #222}
  .stub{margin-top:36px;border-top:1px dashed #777;padding-top:14px}.check{border:1px solid #777;padding:12px 16px;display:flex;justify-content:space-between;align-items:center}.check b{font-size:18px}`,`
  <h1>${r.payer}</h1><div>Provider Payment Services · PO Box ${r.box} · ${r.city}</div><div class="rule"></div>
  <p>${r.lab}<br>${r.labAddress}</p>
  <p><b>Re: claim ${r.claim}</b>, member ${r.patient} (${r.member}), service date ${r.dos}</p>
  <p>Dear provider,<br>We have reviewed the claim above. Our payment decision for each service is listed below. ${r.status}.</p>
  <table><thead><tr><th>Service</th><th class="n">Charged</th><th class="n">Member share</th><th class="n">Our payment</th></tr></thead>
  <tbody>${r.rows.map(x=>`<tr><td>${x.service} (${x.cpt})${x.carc?`<br><i>${why(x)}</i>`:""}</td><td class="n">${x.billed}</td><td class="n">${x.patient}</td><td class="n">${paid(x.paid)}</td></tr>`).join("")}</tbody>
  <tfoot><tr><td>Totals</td><td class="n">${r.billed}</td><td class="n">${r.owed}</td><td class="n">${r.paid}</td></tr></tfoot></table>
  <p>Sincerely,<br>Claims Department, ${r.payer}</p>
  <div class="stub"><small>Payment stub</small><div class="check"><div>Pay to the order of <strong>${r.lab}</strong><br>NPI ${r.npi} · Reference ${r.claim}</div><b>${r.paid}</b></div></div>`);

// Senior Health Program: a typewritten government-style notice with a code glossary.
const seniorHealth=(r:Reply)=>page(`
  body{font:11px/1.45 "Courier New",monospace}h1{font-size:14px;text-align:center;margin:0}.top{border:1px solid #000;padding:10px;display:grid;grid-template-columns:1fr 1fr;gap:2px 20px;margin:12px 0}
  th{border-top:1px solid #000;border-bottom:1px solid #000;font-size:10px}.total td{border-top:1px solid #000;border-bottom:1px solid #000;font-weight:bold}h2{font-size:11px;margin:22px 0 4px}`,`
  <h1>${r.payer.toUpperCase()}<br>PROVIDER REMITTANCE NOTICE</h1>
  <div class="top"><div>PAYEE: ${r.lab.toUpperCase()}</div><div>NPI: ${r.npi}</div><div>CONTRACTOR: PO BOX ${r.box}, ${r.city.toUpperCase()}</div><div>STATUS: ${r.status.toUpperCase()}</div>
    <div>BENE: ${r.patient.toUpperCase()}</div><div>HIC/ID: ${r.member}</div><div>ICN: ${r.claim}</div><div>SERV DATE: ${r.dos}</div></div>
  <table><thead><tr><th>PROC</th><th class="n">UNITS</th><th class="n">BILLED</th><th class="n">PT RESP</th><th class="n">PROV PD</th><th>RC</th></tr></thead>
  <tbody>${r.rows.map(x=>`<tr><td>${x.cpt}</td><td class="n">${x.units}</td><td class="n">${x.billed}</td><td class="n">${x.patient}</td><td class="n">${paid(x.paid)}</td><td>${x.carc?"CO-"+x.carc:""}</td></tr>`).join("")}
  <tr class="total"><td colspan="2">CLAIM TOTALS</td><td class="n">${r.billed}</td><td class="n">${r.owed}</td><td class="n">${r.paid}</td><td></td></tr></tbody></table>
  <h2>REASON CODE GLOSSARY</h2>
  <div>${[...new Set(r.rows.filter(x=>x.carc).map(x=>`CO-${x.carc} &nbsp; ${x.reason||"See payer policy"}`))].join("<br>")||"No adjustment codes on this claim."}</div>`);

// CalCare: claim details in a ruled table, then one itemised block per service.
const calCare=(r:Reply)=>page(`
  header{text-align:center;border-bottom:3px double #222;padding-bottom:10px}header strong{font-size:17px}
  .info{margin:16px 0}.info td{border:1px solid #bbb;width:25%}.info td:nth-child(odd){background:#f5f5f5;font-weight:bold}
  h2{font-size:12px;border-bottom:1px solid #222;margin:16px 0 4px;padding-bottom:3px}.item td{padding:3px 6px}.total{margin-top:18px;border-top:3px double #222}.total td{font-weight:bold}`,`
  <header><strong>${r.payer}</strong><br>PO Box ${r.box}, ${r.city}<br>REMITTANCE SUMMARY · ${r.status}</header>
  <table class="info"><tr><td>Provider</td><td>${r.lab}</td><td>NPI</td><td>${r.npi}</td></tr><tr><td>Member</td><td>${r.patient}</td><td>Member ID</td><td>${r.member}</td></tr>
  <tr><td>Claim</td><td>${r.claim}</td><td>Group</td><td>${r.group}</td></tr><tr><td>Service date</td><td>${r.dos}</td><td>Status</td><td>${r.status}</td></tr></table>
  ${r.rows.map((x,i)=>`<h2>Service ${i+1}: ${x.service} (CPT ${x.cpt})</h2><table class="item"><tr><td>Amount billed</td><td class="n">${x.billed}</td></tr><tr><td>Patient responsibility</td><td class="n">${x.patient}</td></tr>
  <tr><td>Amount paid</td><td class="n">${paid(x.paid)}</td></tr>${x.carc?`<tr><td colspan="2">Reason: ${why(x)}</td></tr>`:""}</table>`).join("")}
  <table class="total"><tr><td>Total paid on ${r.billed} billed</td><td class="n">${r.paid}</td></tr></table>`);

const layouts:Record<string,(reply:Reply)=>string>={"golden-state":goldenState,"pacific-shield":pacificShield,"medicare-sim":seniorHealth,"calcare-medicaid":calCare};

export function renderRemittance(form:ClaimFormData,lines:Line[],payer:string){
  const billed=(line:Line)=>line.rate*line.units;
  const total=(value:(line:Line)=>number)=>money(lines.reduce((sum,line)=>sum+value(line),0));
  const pending=lines.every(line=>line.paid===null);
  return (layouts[payer]??goldenState)({
    payer:escape(form.payer.name),box:escape(form.payer.po_box),city:escape(form.payer.city),
    lab:escape(form.provider.name),labAddress:escape(form.provider.street)+"<br>"+escape(form.provider.city),npi:escape(form.provider.npi),
    claim:escape(form.claim_id),patient:escape(form.patient.name),member:escape(form.member_id),group:escape(form.group_number),dos:escape(form.service_date),
    status:pending?"Payment pending":"Claim processed",billed:total(billed),owed:total(line=>line.patient),paid:pending?"Pending":total(line=>line.paid??0),
    rows:lines.map(line=>({cpt:escape(line.cpt),service:escape(form.lines.find(item=>item.cpt===line.cpt)?.description??""),units:line.units,
      billed:money(billed(line)),patient:money(line.patient),paid:line.paid===null?"Pending":line.paid===0?"Denied":money(line.paid),
      carc:line.carc?escape(line.carc):"",reason:escape(reasons[line.carc]??"")})),
  });
}
