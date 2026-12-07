// Five printable layouts for one claim. Each returns a complete HTML document that is shown
// in an iframe, so these styles never mix with the rest of the website.

export type ClaimFormData = {
  claim_id:string; member_id:string; group_number:string; service_date:string; submitted_date:string;
  patient:{name:string;birth_date:string;sex:string;street:string;city:string};
  payer:{name:string;po_box:string;city:string};
  provider:{name:string;street:string;city:string;npi:string;tax_id:string};
  diagnoses:string[]; authorization_number:string; total_cents:number;
  lines:{cpt:string;description:string;units:number;charge_cents:number;diagnosis:string}[];
};

const money=(cents:number)=>(cents/100).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const us=(iso:string)=>`${iso.slice(5,7)}/${iso.slice(8,10)}/${iso.slice(0,4)}`;
const escape=(value:unknown):unknown=>typeof value==="string"
  ? value.replace(/[&<>"']/g,c=>`&#${c.charCodeAt(0)};`)
  : Array.isArray(value) ? value.map(escape)
  : value&&typeof value==="object" ? Object.fromEntries(Object.entries(value).map(([k,v])=>[k,escape(v)])) : value;

const cell=(span:number,label:string,value="")=>`<div class="c s${span}">${label}<b>${value||"&nbsp;"}</b></div>`;
const blank=(rows:number,columns:number)=>`<tr>${"<td></td>".repeat(columns)}</tr>`.repeat(Math.max(0,rows));
const lab=(d:ClaimFormData)=>[d.provider.name,d.provider.street,d.provider.city].join("<br>");

const base=`*{box-sizing:border-box}body{margin:0;background:#fff;color:#141414;font-family:Arial,Helvetica,sans-serif}
.page{width:816px;min-height:1056px;padding:36px;margin:0 auto;background:#fff}table{width:100%;border-collapse:collapse}.r{text-align:right}
.g{display:grid;grid-template-columns:repeat(12,1fr)}.s1{grid-column:span 1}.s2{grid-column:span 2}.s3{grid-column:span 3}.s4{grid-column:span 4}.s5{grid-column:span 5}.s6{grid-column:span 6}.s7{grid-column:span 7}.s8{grid-column:span 8}.s12{grid-column:span 12}
.box{display:inline-block;width:11px;height:11px;border:1px solid #333;font:700 9px/10px Arial;text-align:center;margin-right:5px;vertical-align:-1px}`;

type Template={name:string;css:string;body:(d:ClaimFormData)=>string};

export const templates:Template[]=[
{name:"CMS-1500",
css:`.page{background:#fff7f4;color:#d2432f}h1{font-size:18px;margin:0}.top{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:5px}
.g{border:1.5px solid #d2432f}.c{border:.5px solid #d2432f;padding:2px 4px;min-height:35px;font-size:7px;text-transform:uppercase}
.c b{display:block;color:#111;font:700 11px "Courier New",monospace}th,td{border:.5px solid #d2432f;font-size:7px;padding:3px;text-align:left;font-weight:400}td{height:29px;color:#111;font:700 11px "Courier New",monospace}`,
body:d=>`<div class="top"><h1>HEALTH INSURANCE CLAIM FORM</h1><div style="color:#111;font:11px 'Courier New',monospace">${d.payer.name}<br>PO BOX ${d.payer.po_box}<br>${d.payer.city}</div></div>
<div class="g">${cell(8,"1. Coverage type","GROUP HEALTH PLAN")}${cell(4,"1a. Insured's ID number",d.member_id)}${cell(5,"2. Patient's name",d.patient.name)}${cell(3,"3. Birth date / sex",us(d.patient.birth_date)+" "+d.patient.sex)}${cell(4,"4. Insured's name",d.patient.name)}
${cell(5,"5. Patient's address",d.patient.street+"<br>"+d.patient.city)}${cell(3,"6. Relationship","SELF")}${cell(4,"7. Insured's address","SAME")}${cell(8,"12. Patient's signature")}${cell(4,"11. Policy group",d.group_number)}${cell(8,"21. Diagnosis","A. "+d.diagnoses[0]+" &nbsp; B. "+d.diagnoses[1])}${cell(4,"23. Prior authorization",d.authorization_number)}</div>
<table><tr><th>24A. Date of service</th><th>B. POS</th><th>D. CPT/HCPCS</th><th>E. Dx</th><th>F. Charges</th><th>G. Units</th><th>J. Provider ID</th></tr>${d.lines.map(l=>`<tr><td>${us(d.service_date)}</td><td>81</td><td>${l.cpt}</td><td>${l.diagnosis===d.diagnoses[0]?"A":"B"}</td><td class="r">${money(l.charge_cents)}</td><td>${l.units}</td><td>${d.provider.npi}</td></tr>`).join("")}${blank(6-d.lines.length,7)}</table>
<div class="g">${cell(3,"25. Federal tax ID",d.provider.tax_id)}${cell(3,"26. Account no.",d.claim_id)}${cell(2,"28. Total charge","$"+money(d.total_cents))}${cell(4,"29. Amount paid")}${cell(4,"31. Signature of supplier",d.provider.name)}${cell(4,"32. Service facility",lab(d))}${cell(4,"33. Billing provider",lab(d)+"<br>NPI "+d.provider.npi)}</div>`},

{name:"UB-04",
css:`.page{padding:24px}.g{border-top:1px solid #8a1c1c;border-left:1px solid #8a1c1c}.c{border-right:1px solid #8a1c1c;border-bottom:1px solid #8a1c1c;padding:1px 3px;min-height:29px;font-size:6.5px;color:#8a1c1c}
.c b{display:block;color:#000;font:700 10px "Courier New",monospace}th{font-size:6.5px;color:#8a1c1c;border:1px solid #8a1c1c;text-align:left;padding:2px}
td{border-left:1px solid #8a1c1c;border-right:1px solid #8a1c1c;font:700 10px "Courier New",monospace;height:18px;padding:0 4px;overflow-wrap:anywhere}tr:nth-child(even) td{background:#fbeaea}.sec{margin-top:5px}`,
body:d=>`<div class="g">${cell(4,"1",lab(d))}${cell(4,"2 Pay-to",d.payer.name+"<br>PO BOX "+d.payer.po_box+"<br>"+d.payer.city)}${cell(3,"3a PAT. CNTL #",d.claim_id)}${cell(1,"4 BILL TYPE","0141")}
${cell(3,"5 FED. TAX NO.",d.provider.tax_id)}${cell(4,"6 STATEMENT COVERS PERIOD",us(d.service_date)+" - "+us(d.service_date))}${cell(5,"7")}${cell(5,"8 PATIENT NAME",d.patient.name)}${cell(7,"9 PATIENT ADDRESS",d.patient.street+", "+d.patient.city)}
${cell(2,"10 BIRTHDATE",us(d.patient.birth_date))}${cell(1,"11 SEX",d.patient.sex)}${cell(2,"12 ADMIT DATE",us(d.service_date))}${cell(1,"14 TYPE","3")}${cell(1,"15 SRC","1")}${cell(1,"17 STAT","01")}${cell(4,"18-28 CONDITION CODES")}</div>
<table class="sec"><tr><th>42 REV. CD.</th><th>43 DESCRIPTION</th><th>44 HCPCS</th><th>45 SERV. DATE</th><th>46 UNITS</th><th>47 TOTAL CHARGES</th><th>48 NON-COVERED</th></tr>${d.lines.map(l=>`<tr><td>0300</td><td>${l.description.toUpperCase()}</td><td>${l.cpt}</td><td>${us(d.service_date)}</td><td class="r">${l.units}</td><td class="r">${money(l.charge_cents)}</td><td></td></tr>`).join("")}${blank(20-d.lines.length,7)}<tr><td>0001</td><td>PAGE 1 OF 1 &nbsp; TOTALS</td><td></td><td>${us(d.submitted_date)}</td><td></td><td class="r">${money(d.total_cents)}</td><td></td></tr></table>
<div class="g sec">${cell(4,"50 PAYER NAME",d.payer.name)}${cell(2,"51 HEALTH PLAN ID",d.payer.po_box)}${cell(1,"52 REL","Y")}${cell(1,"53 ASG","Y")}${cell(2,"55 EST. AMT DUE",money(d.total_cents))}${cell(2,"56 NPI",d.provider.npi)}
${cell(4,"58 INSURED'S NAME",d.patient.name)}${cell(1,"59 P.REL","18")}${cell(3,"60 INSURED'S UNIQUE ID",d.member_id)}${cell(4,"62 INSURANCE GROUP NO.",d.group_number)}${cell(6,"63 TREATMENT AUTHORIZATION CODES",d.authorization_number)}${cell(6,"65 EMPLOYER NAME")}${cell(3,"67 DX",d.diagnoses[0])}${cell(3,"67A",d.diagnoses[1])}${cell(3,"69 ADMIT DX",d.diagnoses[0])}${cell(3,"76 ATTENDING NPI",d.provider.npi)}${cell(12,"80 REMARKS")}</div>
<div style="color:#8a1c1c;font:700 10px Arial;margin-top:4px">UB-04 CMS-1450</div>`},

{name:"Superbill",
css:`h2{margin:0;font-size:22px;color:#0f4c5c}.hd{display:flex;justify-content:space-between;border-bottom:4px solid #0f4c5c;padding-bottom:8px;font-size:11px;line-height:1.5}
.info{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px 18px;margin:10px 0;font-size:10px}.info div{border-bottom:1px solid #999;padding-bottom:2px}.info b{display:block;font-size:12px}
h3{background:#0f4c5c;color:#fff;font-size:11px;padding:4px 8px;margin:14px 0 0}td,th{border:1px solid #c5d3d7;font-size:11px;padding:6px 8px;text-align:left}tr.on td{background:#e6f1f3;font-weight:700}.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px}`,
body:d=>{const offered=[["80053","Comprehensive metabolic panel"],["85025","CBC with differential"],["81479","Molecular pathology procedure"],["87635","SARS-CoV-2 amplified probe"],["83036","Hemoglobin A1c"],["80061","Lipid panel"],["84443","Thyroid stimulating hormone"],["80048","Basic metabolic panel"],["87086","Urine culture"]];
return `<div class="hd"><div><h2>${d.provider.name}</h2>${d.provider.street}, ${d.provider.city}<br>NPI ${d.provider.npi} · Tax ID ${d.provider.tax_id}</div><div class="r"><b style="font-size:16px">SUPERBILL</b><br>Encounter ${d.claim_id}<br>Date of service ${us(d.service_date)}</div></div>
<div class="info"><div>Patient<b>${d.patient.name}</b></div><div>DOB / Sex<b>${us(d.patient.birth_date)} · ${d.patient.sex}</b></div><div>Account<b>${d.member_id}</b></div><div>Address<b>${d.patient.street}, ${d.patient.city}</b></div><div>Insurance<b>${d.payer.name}</b></div><div>Group<b>${d.group_number}</b></div></div>
<h3>LABORATORY SERVICES</h3><table><tr><th>✓</th><th>CPT</th><th>Description</th><th class="r">Fee</th></tr>${offered.map(([code,name])=>{const mine=d.lines.filter(l=>l.cpt===code);return `<tr class="${mine.length?"on":""}"><td><span class="box">${mine.length?"X":""}</span></td><td>${code}</td><td>${name}</td><td class="r">${mine.length?money(mine.reduce((sum,l)=>sum+l.charge_cents,0)):""}</td></tr>`;}).join("")}</table>
<div class="cols"><div><h3>DIAGNOSIS (ICD-10)</h3><table>${d.diagnoses.map(code=>`<tr class="on"><td><span class="box">X</span>${code}</td></tr>`).join("")}</table></div>
<div><h3>CHARGES</h3><table><tr><td>Total charges</td><td class="r">$${money(d.total_cents)}</td></tr><tr class="on"><td>Billed to insurance</td><td class="r">$${money(d.total_cents)}</td></tr></table><div style="margin-top:50px;border-top:1px solid #333;font-size:10px">Provider signature</div></div></div>`;}},

{name:"Itemized statement",
css:`.page{font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;font-variant-numeric:tabular-nums;display:flex;flex-direction:column}.hd{display:flex;justify-content:space-between}h2{margin:0;font-size:20px}h1{margin:0;font-size:24px;font-weight:600;letter-spacing:2px}
.due{border:2px solid #111;padding:10px 18px;text-align:center;margin:18px 0 10px;align-self:flex-end;min-width:230px}.due b{display:block;font-size:26px}
th{border-bottom:2px solid #111;font-size:11px;text-align:left;padding:5px}td{border-bottom:1px dotted #888;font-size:12px;padding:8px 5px}
.stub{margin-top:auto;border-top:2px dashed #444;padding-top:14px;font-size:12px;display:grid;grid-template-columns:1fr 1fr;gap:20px}.line{border-bottom:1px solid #333;height:26px}`,
body:d=>`<div class="hd"><div><h2>${d.provider.name}</h2><div style="font-size:12px">${d.provider.street}<br>${d.provider.city}</div></div><div class="r"><h1>STATEMENT</h1><div style="font-size:12px">Statement date ${us(d.submitted_date)}<br>Account ${d.member_id}<br>Invoice ${d.claim_id}</div></div></div>
<div class="due">AMOUNT BILLED TO INSURANCE<b>$${money(d.total_cents)}</b></div><p style="font-size:12px;margin:0 0 18px"><b>${d.patient.name}</b><br>${d.patient.street}<br>${d.patient.city}</p>
<table><tr><th>Date</th><th>Code</th><th>Service</th><th class="r">Qty</th><th class="r">Charge</th></tr>${d.lines.map(l=>`<tr><td>${us(d.service_date)}</td><td>${l.cpt}</td><td>${l.description}</td><td class="r">${l.units}</td><td class="r">${money(l.charge_cents)}</td></tr>`).join("")}</table>
<p style="font-size:12px">Submitted to ${d.payer.name}, PO Box ${d.payer.po_box}, ${d.payer.city}. Group ${d.group_number}. Diagnosis ${d.diagnoses.join(", ")}.</p>
<div class="stub"><div><b>PAYMENT COUPON</b><br>Detach and return with payment<br><br>${lab(d)}</div><div>Account ${d.member_id}<br>Invoice ${d.claim_id}<br>Amount enclosed<div class="line"></div>Signature<div class="line"></div></div></div>`},

{name:"Member claim form",
css:`.page{font-size:11px}.hd{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:3px solid #000;padding-bottom:8px;margin-bottom:8px;font-size:10px}h2{margin:0;font-size:18px}
h3{font-size:12px;border-bottom:1.5px solid #000;margin:16px 0 6px;padding-bottom:3px}.row{display:flex;gap:16px;margin:9px 0}.fld{flex:1}.fld span{display:block;font-size:8.5px;color:#555}.fld b{display:block;border-bottom:1px solid #333;min-height:18px;font:13px Arial;padding:1px 2px}
td,th{border:1px solid #666;padding:5px 7px;font-size:11px;text-align:left}th{background:#eee;font-size:9px}p{font-size:9.5px;line-height:1.45;color:#333}`,
body:d=>{const f=(label:string,value="",width=1)=>`<div class="fld" style="flex:${width}"><span>${label}</span><b>${value}</b></div>`;
return `<div class="hd"><h2>MEDICAL CLAIM REIMBURSEMENT FORM</h2><div class="r">Form MC-100<br>Please print or type</div></div>
<p>Complete all sections. Attach an itemized bill from your provider. Mail to ${d.payer.name}, Claims Dept, PO Box ${d.payer.po_box}, ${d.payer.city}.</p>
<h3>SECTION A — SUBSCRIBER INFORMATION</h3><div class="row">${f("Subscriber name",d.patient.name,2)}${f("Member ID",d.member_id)}${f("Group number",d.group_number)}</div><div class="row">${f("Street address",d.patient.street)}${f("City, state, ZIP",d.patient.city)}</div>
<h3>SECTION B — PATIENT INFORMATION</h3><div class="row">${f("Patient name",d.patient.name,2)}${f("Date of birth",us(d.patient.birth_date))}${f("Sex",d.patient.sex,.4)}</div><div class="row"><div>Relationship to subscriber: &nbsp;<span class="box">X</span>Self <span class="box"></span>Spouse <span class="box"></span>Child</div></div>
<h3>SECTION C — PROVIDER INFORMATION</h3><div class="row">${f("Provider / laboratory",d.provider.name,2)}${f("NPI",d.provider.npi)}${f("Tax ID",d.provider.tax_id)}</div><div class="row">${f("Provider address",d.provider.street+", "+d.provider.city)}</div>
<h3>SECTION D — SERVICES</h3><table><tr><th>DATE</th><th>PROCEDURE CODE</th><th>DESCRIPTION OF SERVICE</th><th>DIAGNOSIS</th><th class="r">CHARGE</th></tr>${d.lines.map(l=>`<tr><td>${us(d.service_date)}</td><td>${l.cpt}</td><td>${l.description}</td><td>${l.diagnosis}</td><td class="r">$${money(l.charge_cents)}</td></tr>`).join("")}${blank(6-d.lines.length,5)}<tr><td colspan="4" class="r"><b>TOTAL</b></td><td class="r"><b>$${money(d.total_cents)}</b></td></tr></table>
<h3>SECTION E — AUTHORIZATION</h3><p>I certify that the information above is correct and authorize the release of any medical information necessary to process this claim.</p><div class="row">${f("Signature of subscriber","",3)}${f("Date")}</div>`;}},
];

export function renderClaimForm(index:number,data:ClaimFormData){
  const template=templates[index];
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${template.name}</title><style>${base}${template.css}</style></head><body><div class="page">${template.body(escape(data) as ClaimFormData)}</div></body></html>`;
}

// Random, but never the same layout twice in a row.
export function nextTemplate(previous:number|null,random=Math.random){
  if(previous===null||previous<0||previous>=templates.length) return Math.floor(random()*templates.length);
  const pick=Math.floor(random()*(templates.length-1));
  return pick>=previous?pick+1:pick;
}
