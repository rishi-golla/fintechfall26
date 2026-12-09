// What the lab sends back to the insurer, laid out as a document. The facts and the reasoning come from
// the agents' proposal; this file only formats them.
import type { ClaimFormData } from "./templates";

export type Sent={action:string;expected_recovery_usd:string;claim_line_ids:string[];draft:{content?:string;delta?:{field:string;value:unknown;claim_line_id?:string}[]}|null};
export type Finding={claim_line_id:string;rationale:string;evidence_refs:string[]};
export type Line={id:string;cpt:string;units:number;rate:number;patient:number;paid:number|null;carc:string};

export const titles:Record<string,string> = {appeal:"Appeal of a denied claim",payment_dispute:"Request for payment reconsideration",corrected_claim:"Corrected claim"};
export const reasons:Record<string,string> = {"15":"authorization number missing or invalid","18":"duplicate claim","27":"coverage had ended on the service date","29":"filing time limit expired","50":"not medically necessary",
  "97":"included in another service","151":"units not supported","197":"prior authorization absent"};
const fields:Record<string,string> = {icd10:"Diagnosis code (ICD-10)",modifier:"Procedure modifier",authorization_number:"Authorization number"};
const escape=(value:unknown)=>String(value).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]!));
const money=(cents:number)=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);

export function renderDispute(sent:Sent,form:ClaimFormData,lines:Line[],findings:Finding[],documents:string[]){
  const disputed=lines.filter(line=>sent.claim_line_ids.includes(line.id));
  const argued=findings.filter(finding=>sent.claim_line_ids.includes(finding.claim_line_id));
  const description=(cpt:string)=>form.lines.find(line=>line.cpt===cpt)?.description??"";
  const cpt=(id?:string)=>lines.find(line=>line.id===id)?.cpt??"";
  const corrected=sent.action==="corrected_claim";
  const amount=money(Math.round(Number(sent.expected_recovery_usd)*100));
  const detail=(label:string,value:string)=>`<div><small>${label}</small>${escape(value)}</div>`;
  return `<!doctype html><meta charset="utf-8"><style>
    body{font:13px/1.5 Georgia,"Times New Roman",serif;color:#111;margin:0;padding:40px 48px}
    header{display:flex;justify-content:space-between;border-bottom:2px solid #111;padding-bottom:12px;margin-bottom:18px}
    h1{font-size:17px;margin:18px 0 12px} h2{font-size:13px;margin:18px 0 6px}
    .facts{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;border:1px solid #999;padding:10px}
    small{display:block;font:10px Helvetica,Arial,sans-serif;text-transform:uppercase;color:#555}
    table{width:100%;border-collapse:collapse;margin-top:6px} th,td{border:1px solid #999;padding:5px 7px;text-align:left;vertical-align:top}
    th{font:bold 10px Helvetica,Arial,sans-serif;text-transform:uppercase;background:#eee}
  </style>
  <header><div><strong>${escape(form.provider.name)}</strong><br>${escape(form.provider.street)}<br>${escape(form.provider.city)}</div>
    <div>NPI ${escape(form.provider.npi)}<br>Tax ID ${escape(form.provider.tax_id)}</div></header>
  <div>${escape(form.payer.name)}<br>Claims Department<br>PO Box ${escape(form.payer.po_box)}<br>${escape(form.payer.city)}</div>
  <h1>${escape(titles[sent.action]??sent.action)}${corrected?" (replacement claim, frequency code 7)":""}</h1>
  <div class="facts">${detail("Patient",form.patient.name)}${detail("Date of birth",form.patient.birth_date)}${detail("Member ID",form.member_id)}
    ${detail("Group number",form.group_number)}${detail("Original claim number",form.claim_id)}${detail("Date of service",form.service_date)}</div>
  <p>${corrected?"Please replace the original claim with the corrected information below and reprocess it.":"We ask you to review your decision on the claim below and issue the amount owed."}</p>
  <table><tr><th>Code</th><th>Service</th><th>Your reason</th><th>Owed under contract</th><th>You paid</th></tr>
    ${disputed.map(line=>`<tr><td>${escape(line.cpt)}</td><td>${escape(description(line.cpt))}</td>
      <td>${line.carc?escape("CARC "+line.carc+(reasons[line.carc]?": "+reasons[line.carc]:"")):"Paid below contract rate"}</td>
      <td>${money(Math.max(0,line.rate*line.units-line.patient))}</td><td>${line.paid===null?"Pending":money(line.paid)}</td></tr>`).join("")}</table>
  ${corrected&&sent.draft?.delta?`<h2>Corrections</h2><table><tr><th>Code</th><th>Field</th><th>Corrected value</th></tr>
    ${sent.draft.delta.map(change=>`<tr><td>${escape(cpt(change.claim_line_id))}</td><td>${escape(fields[change.field]??change.field)}</td><td>${escape(change.value)}</td></tr>`).join("")}</table>`:""}
  ${argued.length?`<h2>${corrected?"Basis for the correction":"Why we disagree"}</h2><ul>${argued.map(finding=>`<li>${escape(cpt(finding.claim_line_id))}: ${escape(finding.rationale)}</li>`).join("")}</ul>`:""}
  <p><strong>Amount requested: ${amount}</strong></p>
  ${documents.length?`<h2>Enclosures</h2><ul>${documents.map(name=>`<li>${escape(name)}</li>`).join("")}</ul>`:""}
  <p>Sincerely,<br>Billing Department, ${escape(form.provider.name)}</p>`;
}
