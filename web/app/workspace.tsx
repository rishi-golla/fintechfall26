"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUpRight, Bot, Check, ChevronDown, CircleDollarSign, ClipboardList, Database, FileText, FlaskConical, GitBranch, LayoutDashboard, ListFilter, Radio, ScrollText, ShieldCheck, Sparkles } from "lucide-react";
import { Background, ReactFlow } from "@xyflow/react";

type Role = "analyst" | "manager" | "editor";
import { ClaimFormViewer } from "./claim-forms/ClaimFormViewer";
type Case = {status:string;stage:string;stage_label:string;case_id:string; claim_id:string; payer:string; priority:string; risk_cents:number; deadline:string; reasons:string[]};
type Finding = {rule:string; line_id:string; cents:number; evidence_refs:string[]};
type Detail = Omit<Case,"reasons"> & {reasons:Finding[];note:string|null;retryable:boolean;recovered_cents:number};
type Line = {id:string; cpt:string; units:number; rate:number; patient:number; paid:number|null; carc:string};
type Claim = {id:string;patient_id:string;payer:string; deadline:string; dos:string; lines:Line[]};
type Evidence = {doc_id:string; kind:string; text:string};
type Review = {proposal:{proposal_id:string; case_id:string; state:string; version:number; recovery:number; deadline:string; editor:string|null; note:string};
  payer:{outcome:string; recovered_cents:number}|null; events:{version:number;actor:string;decision:string}[]};

const payers:Record<string,string> = {"golden-state":"Golden State Health Plan","pacific-shield":"Pacific Shield","medicare-sim":"Medicare (simulated)","calcare-medicaid":"CalCare Medicaid"};
const rules:Record<string,string> = {"R-01":"Denied line","R-02":"Underpayment","R-03":"Partial denial","R-04":"Bundling","R-05":"Authorization on file","R-06":"Supporting diagnosis","R-07":"Repeat test","R-08":"Timely filing","R-09":"Secondary coverage","R-10":"Missing remit","R-11":"Filing deadline"};
const states:Record<string,string> = {needs_analyst:"Needs analyst",needs_manager:"Needs manager",approved:"Approved for submission",closed:"Closed",rejected:"Rejected"};
const stageNames:Record<string,string> = {queued:"Queued",investigating:"Investigating",awaiting_approval:"Awaiting approval",paid:"Paid",closed:"Closed, nothing recovered",rejected:"Rejected",blocked:"Blocked",waiting:"Waiting on records",manual:"Manual review",no_action:"No action needed"};
const stageTone:Record<string,string> = {paid:"green",blocked:"red",rejected:"red",waiting:"amber",manual:"amber",awaiting_approval:"blue",queued:"neutral",investigating:"blue",closed:"neutral",no_action:"neutral"};
const money = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);
const hero = "/cases/CASE-V5-X42-10423";
const heroId = "CASE-V5-X42-10423";
const count = (n:number) => n.toLocaleString("en-US");

async function api<T>(path:string, role?:Role, body?:unknown):Promise<T>{
  const response = await fetch("/api/"+path, {cache:"no-store", method:body ? "POST":"GET",
    headers:{...(role ? {"x-demo-role":role}:{}),...(body ? {"Content-Type":"application/json"}:{})},
    body:body ? JSON.stringify(body):undefined});
  const value = await response.json();
  if(!response.ok) throw new Error(typeof value.detail==="string" ? value.detail : "The request could not be completed.");
  return value;
}

export function Workspace({initialView}:{initialView:string[]}){
  const [client] = useState(() => new QueryClient({defaultOptions:{queries:{retry:false,staleTime:2000}}}));
  return <QueryClientProvider client={client}><Shell initialView={initialView}/></QueryClientProvider>;
}

const primary = [["/platform","Overview",LayoutDashboard],["/claims","Claims queue",ClipboardList],["/review","Review inbox",ShieldCheck],["/audit","Audit trail",ScrollText]] as const;
const secondary = [["/agents","Agents",Bot],["/learning","Learning",Sparkles],["/scoreboard","Scoreboard",Activity],["/demo","Demo console",FlaskConical]] as const;

function Shell({initialView}:{initialView:string[]}){
  const pathname=usePathname();
  const [role,setRole]=useState<Role>("analyst");
  const live=false;
  const client=useQueryClient();
  useEffect(()=>{
    // Poll the shared API until a durable change stream is available.
    const interval=window.setInterval(()=>{void client.invalidateQueries();},5000);
    return ()=>window.clearInterval(interval);

  },[client]);
  const [view,id,tab]=pathname?.split("/").filter(Boolean) ?? initialView;
  const active=view==="cases"?"/claims":"/"+(view??"");
  const nav=(links:typeof primary | typeof secondary)=>links.map(([url,label,Icon])=>
    <Link key={url} href={url} aria-current={active===url?"page":undefined}><Icon size={17}/>{label}</Link>);
  return <div className="shell">
    <aside className="sidebar">
      <Link href="/" className="brand" aria-label="ClaimForge landing page"><span className="logomark"><Activity size={20}/></span>ClaimForge</Link>
      <div className="org"><span className="org-mark">B</span><span>Bayview Diagnostics<small>Lab operations</small></span></div>
      <nav aria-label="Workspace navigation"><p>Workspace</p>{nav(primary)}<p>Platform</p>{nav(secondary)}</nav>
      <div className="side-foot"><Database size={16}/> Synthetic workspace</div>
    </aside>
    <div className="main-column">
      <header className="top"><span>Workspace <span className="slash">/</span> {([...primary,...secondary].find(([url])=>url===active)?.[1])??"Overview"}</span>
        <div className="top-right"><span className="connection"><Radio size={15}/>{live?"Live updates":"Polling"}</span>
        <label>Demo reviewer <select value={role} onChange={e=>setRole(e.target.value as Role)}><option value="analyst">Analyst</option><option value="manager">Manager</option><option value="editor">Editor</option></select></label></div>
      </header>
      <main>
        {view==="platform" && <Overview/>}
        {view==="claims" && <Queue/>}
        {view==="cases" && id && <CaseView key={id} id={id} tab={tab} role={role}/>}
        {view==="review" && <><Heading title="Review inbox" description="Independent verification results from stored investigations."/><ReviewInbox role={role}/></>}
        {view==="audit" && <><Heading title="Audit trail" description="Integrity of persisted verification events."/><Audit role={role}/></>}
        {view==="demo" && <Demo role={role}/>}
        {view==="scoreboard" && <><Heading title="Scoreboard" description="Screening, investigation and recovery measured against the hidden answer key."/><Metrics detail/></>}
        {view==="agents" && <><Heading title="Agents" description="Live status of the seven agents. Updates every 2 seconds."/><Agents/></>}
        {view==="learning" && <><Heading title="Learning" description="Scoped lessons and instruction revisions."/><Learning/></>}
        {!(["platform","claims","review","audit","demo","scoreboard","agents","learning"].includes(view)||(view==="cases"&&id)) && <Heading title="Page unavailable" description="Open the claims queue to return to the workspace."/>}
      </main>
    </div>
  </div>;
}

function Heading({title,description,action}:{title:string;description?:string;action?:ReactNode}){
  return <div className="heading"><div><h1>{title}</h1>{description&&<p>{description}</p>}</div>{action}</div>;
}

function Panel({children}:{children:ReactNode}){return <section className="panel">{children}</section>;}
function ErrorText({error}:{error:Error}){return <p className="error" role="alert">{error.message}</p>;}
type Board = {planted_claims:number;detected_claims:number;flagged_claims:number;precision:number|null;recall:number|null;correct_action_rate:number|null;identified_cents:number;evaluated_lines:number;false_appeals:number;false_appeal_rate:number|null;expected_recovery_cents:number;recovered_cents:number;investigated_cases:number};
const pct=(value:number|null|undefined)=>value===null||value===undefined?"—":(value*100).toFixed(1)+"%";
function Metrics({detail=false}:{detail?:boolean}){
  const overview=useQuery({queryKey:["overview"],queryFn:()=>api<{claims:number;cases:number;risk_cents:number;urgent:number|null;recovered_cents:number;stages:Record<string,number>}>("workspace/overview")});
  const board=useQuery({queryKey:["scoreboard"],queryFn:()=>api<Board>("workspace/scoreboard"),enabled:detail});
  if(overview.error) return <ErrorText error={overview.error}/>;
  if(!overview.data) return <p role="status">Loading totals…</p>;
  const data=overview.data;
  const tiles=[["Total claims",count(data.claims),Database],["Flagged cases",count(data.cases),ClipboardList],["Open at risk",money(data.risk_cents),Activity],
    ["Recovered (payer decisions)",money(data.recovered_cents),CircleDollarSign]] as const;
  const order=["queued","investigating","awaiting_approval","paid","rejected","blocked","waiting","manual","no_action","closed"];
  const b=board.data;
  return <><div className="tiles">{tiles.map(([label,value,Icon])=><div className="tile" key={label}><span><Icon size={17}/>{label}</span><strong>{value}</strong></div>)}</div>
    <div className="panel inner"><h2>Case status</h2><div className="stage-row">{order.filter(k=>data.stages[k]).map(k=>
      <Link key={k} className={"stage "+(stageTone[k]??"neutral")} href={"/claims?stage="+k}><strong>{count(data.stages[k])}</strong><span>{stageNames[k]}</span></Link>)}
      {!Object.keys(data.stages).length&&<p>No cases yet.</p>}</div>
      {(data.stages.blocked||data.stages.rejected)?<p className="muted">Blocked and rejected cases show the reason on the case page and can be retried there.</p>:null}</div>
    {b&&<div className="panel inner"><h2>Answer key evaluation</h2>
      <div className="tiles"><div className="tile"><span>Screening recall</span><strong>{pct(b.recall)}</strong><small>{b.detected_claims}/{b.planted_claims} planted claims flagged</small></div>
      <div className="tile"><span>Screening precision</span><strong>{pct(b.precision)}</strong><small>{b.detected_claims}/{b.flagged_claims} flagged claims have a real issue</small></div>
      <div className="tile"><span>Correct action rate</span><strong>{pct(b.correct_action_rate)}</strong><small>{b.evaluated_lines} lines from {b.investigated_cases} investigated cases</small></div>
      <div className="tile"><span>False appeal rate</span><strong>{pct(b.false_appeal_rate)}</strong><small>{b.false_appeals} outbound actions on correct denials</small></div></div>
      <p>Dollars identified {money(b.identified_cents)} of {money(b.expected_recovery_cents)} planted · recovered by simulated payer {money(b.recovered_cents)}</p></div>}</>;
}
function LiveFeed(){
  const feed=useQuery({queryKey:["activity"],refetchInterval:3000,queryFn:()=>api<{items:{case_id:string;payer:string;risk_cents:number;stage:string;stage_label:string}[]}>("workspace/activity")});
  return <Panel><div className="inner"><h2><span className="live-dot" aria-hidden="true"/> Live activity</h2><p className="muted">New claims arrive continuously and agents investigate them automatically. Approval stays with a person.</p>
    {feed.error?<ErrorText error={feed.error}/>:<ul className="feed">{feed.data?.items.map(i=><li key={i.case_id}><Link href={"/cases/"+i.case_id}>{i.case_id}</Link><span>{payers[i.payer]??i.payer}</span><span>{money(i.risk_cents)}</span><span className={"badge "+(stageTone[i.stage]??"neutral")}>{i.stage_label}</span></li>)}</ul>}</div></Panel>;
}
function Overview(){
  return <>
    <Heading title="Workspace overview" description="Screening and recovery activity for Bayview Diagnostics." action={<Link className="button primary" href="/claims">Open claims queue <ArrowRight size={17}/></Link>}/>
    <Metrics/>
    <LiveFeed/>
    <section className="workspace-featured panel">
      <div><h2>Featured investigation</h2><p>CASE-0042 · Authorization denial and contract underpayment</p></div>
      <Link className="button" href={hero}>Open case <ArrowUpRight size={16}/></Link>
    </section>
    <div className="section-intro"><div><h2>Priority cases</h2><p>Start with filing deadlines and dollars at risk.</p></div><Link href="/claims">View all cases <ArrowRight size={15}/></Link></div>
    <Queue compact/>
  </>;
}

function Queue({compact=false}:{compact?:boolean}){
  const [payer,setPayer]=useState("");
  const [priority,setPriority]=useState("");
  const [sort,setSort]=useState("priority");
  const [advanced,setAdvanced]=useState<Record<string,string>>({});
  const [stage,setStage]=useState(()=>typeof window==="undefined"?"":new URLSearchParams(window.location.search).get("stage")??"");
  const [page,setPage]=useState(1);
  const [pageInput,setPageInput]=useState("1");
  const goToPage=(value:number)=>{setPage(value);setPageInput(String(value));};
  const params=new URLSearchParams({sort,limit:compact?"4":"25",...(payer?{payer}:{}),...(priority?{priority}:{}),...(stage?{stage}:{}),page:String(page),...advanced});
  const result=useQuery({queryKey:["cases",params.toString()],staleTime:0,queryFn:()=>api<{items:Case[];next_cursor:string|null;page:number;total:number;total_pages:number}>("cases?"+params)});
  const resolvedPage=result.data?.page;
  useEffect(()=>{
    if(resolvedPage!==undefined){setPage(resolvedPage);setPageInput(String(resolvedPage));}
  },[resolvedPage]);
  return <>
    {!compact&&<Heading title="Claims queue" description="Triage screened claims by payer, urgency, and potential recovery." action={<Link className="button primary" href={hero}>Open demo case <ArrowUpRight size={16}/></Link>}/>}
    <Panel>
      {!compact&&<div className="filters"><div className="filter-icon"><ListFilter size={17}/></div><label>Payer<select aria-label="Payer" value={payer} onChange={e=>{setPayer(e.target.value);goToPage(1);}}><option value="">All payers</option>{Object.entries(payers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label>Priority<select aria-label="Priority" value={priority} onChange={e=>{setPriority(e.target.value);goToPage(1);}}><option value="">All priorities</option><option value="P0">Urgent</option><option value="P1">Standard</option></select></label>
      <label>Status<select aria-label="Status" value={stage} onChange={e=>{setStage(e.target.value);goToPage(1);}}><option value="">All statuses</option>{Object.entries(stageNames).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
      <label>Sort by<select aria-label="Sort by" value={sort} onChange={e=>{setSort(e.target.value);goToPage(1);}}><option value="priority">Priority</option><option value="risk">Dollars at risk</option></select></label></div>}
      {!compact&&<details className="more-filters"><summary>More filters{Object.keys(advanced).length ? ` (${Object.keys(advanced).length})` : ""}</summary>
        <form className="filters" onSubmit={e=>{
          e.preventDefault();const data=new FormData(e.currentTarget);
          const values=Object.fromEntries([...data].filter(([,value])=>String(value).trim()).map(([key,value])=>[key,String(value).trim()]));
          for(const field of ["min_cents","max_cents"]) if(values[field]) values[field]=String(Math.round(Number(values[field])*100));
          setAdvanced(values);goToPage(1);
        }}>
          <label>CPT<input name="cpt" maxLength={5} /></label>
          <label>CARC<input name="carc" maxLength={4} /></label>
          <label>Screen reason<select name="reason"><option value="">All reasons</option>{Object.entries(rules).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label>Routing status<select name="routing"><option value="">Any status</option><option value="queued">Queued</option><option value="assigned">Assigned</option></select></label>
          <label>Minimum at risk ($)<input name="min_cents" type="number" min="0" step=".01"/></label>
          <label>Maximum at risk ($)<input name="max_cents" type="number" min="0" step=".01"/></label>
          <label>Due by<input name="due_by" type="date"/></label>
          <button className="primary">Apply filters</button>
          <button type="reset" onClick={()=>{setAdvanced({});goToPage(1);}}>Clear</button>
        </form>
      </details>}
      {result.error?<ErrorText error={result.error}/>:!result.data?<p className="message" role="status">Loading claims…</p>:
      <><div className="table-scroll"><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Flag</th><th scope="col">Status</th><th scope="col">Priority</th><th scope="col">Filing deadline</th><th scope="col" className="numeric">At risk</th></tr></thead>
      <tbody>{result.data.items.map(item=><tr key={item.case_id}><td><Link className="case-link" href={"/cases/"+item.case_id}>{item.case_id}</Link><small>{item.claim_id}</small></td><td>{payers[item.payer]??item.payer}</td><td>{item.reasons.map(rulesFor).join(" · ")}</td>
        <td><span className={"badge "+(stageTone[item.stage]??"neutral")}>{item.stage_label}</span></td><td><span className={item.priority==="P0"?"badge amber":"badge neutral"}>{item.priority==="P0"?"Urgent":"Standard"}</span></td><td>{item.deadline}</td><td className="numeric"><strong>{money(item.risk_cents)}</strong></td></tr>)}</tbody></table></div>
      {!result.data.items.length&&<p className="message">No cases match these filters.</p>}
      {!compact&&<div className="pager">
        <button disabled={result.data.page<=1||result.isFetching} onClick={()=>goToPage(result.data!.page-1)}><ArrowLeft size={14}/> Previous</button>
        <form onSubmit={e=>{
          e.preventDefault();const requested=Number(pageInput);
          if(Number.isInteger(requested)&&requested>=1&&requested<=result.data!.total_pages) goToPage(requested);
        }} style={{display:"flex",alignItems:"center",gap:"0.5rem",flexWrap:"wrap"}}>
          <label htmlFor="claims-page">Page</label>
          <input id="claims-page" aria-label="Page number" type="number" min={1} max={Math.max(1,result.data.total_pages)} step={1} required
            value={result.data.total_pages?pageInput:"0"} disabled={!result.data.total_pages}
            onChange={e=>setPageInput(e.target.value)} style={{width:"5rem"}}/>
          <span>of {result.data.total_pages} · {count(result.data.total)} cases</span>
          <button type="submit" disabled={!result.data.total_pages||result.isFetching}>Go</button>
        </form>
        <button disabled={!result.data.total_pages||result.data.page>=result.data.total_pages||result.isFetching}
          onClick={()=>goToPage(result.data!.page+1)}>Next <ArrowRight size={14}/></button>
      </div>}</>}
    </Panel>
  </>;
}
function rulesFor(rule:string){return rules[rule]??rule;}

function CaseView({id,tab,role}:{id:string;tab?:string;role:Role}){
  const record=useQuery({queryKey:["case",id],queryFn:()=>api<Detail>("cases/"+id)});
  const claim=useQuery({queryKey:["claim",record.data?.claim_id],queryFn:()=>api<Claim>("claims/"+record.data?.claim_id),enabled:!!record.data});
  const docs=useQuery({queryKey:["documents",record.data?.claim_id],queryFn:()=>api<{documents:Evidence[]}>("claims/"+record.data?.claim_id+"/documents"),enabled:!!record.data});
  const [evidence,setEvidence]=useState<string>();
  const selected=docs.data?.documents.find(doc=>doc.doc_id===evidence);
  if(record.error||claim.error) return <ErrorText error={(record.error??claim.error)!}/>;
  if(!record.data||!claim.data) return <p role="status">Loading case…</p>;
  const item=record.data, data=claim.data;
  return <>
    <Link className="back" href="/claims"><ArrowLeft size={15}/> Claims queue</Link>
    <Heading title={id} description={item.claim_id+" · "+(payers[data.payer]??data.payer)} action={<span className={"badge "+(stageTone[item.stage]??"neutral")}>{item.stage_label}</span>}/>
    <CaseStatus item={item} id={id}/>
    <div className="tabs"><Link aria-current={!tab?"page":undefined} href={"/cases/"+id}>Investigation</Link><Link aria-current={tab==="trace"?"page":undefined} href={"/cases/"+id+"/trace"}>Agent trace</Link>
      <Link aria-current={tab==="review"?"page":undefined} href={"/cases/"+id+"/review"}>Review</Link></div>
    {tab==="trace"?<Trace id={id}/>:tab==="review"?<ReviewCard role={role} caseId={id}/>:<>
    <div className="case-layout">
      <Panel><div className="panel-heading"><h2>Claim lines</h2><span>Service {data.dos}</span></div><div className="table-scroll"><table><thead><tr><th scope="col">CPT</th><th scope="col">Adjustment</th><th scope="col" className="numeric">Expected</th><th scope="col" className="numeric">Paid</th><th scope="col" className="numeric">Shortfall</th></tr></thead>
      <tbody>{data.lines.map(line=>{const expected=Math.max(0,line.rate*line.units-line.patient);return <tr key={line.id}><td><strong>{line.cpt}</strong><small>{line.id}</small></td><td>{line.carc?"CARC "+line.carc:"—"}</td><td className="numeric">{money(expected)}</td><td className="numeric">{line.paid===null?"Pending":money(line.paid)}</td><td className="numeric"><strong>{money(Math.max(0,expected-(line.paid??0)))}</strong></td></tr>;})}</tbody></table></div>
      <div className="inner"><h2>Screening findings</h2>{item.reasons.map(f=><div className="finding" key={f.rule+f.line_id}><span className="badge neutral">{f.rule}</span><strong>{rulesFor(f.rule)}</strong><small>{f.line_id}</small></div>)}</div></Panel>
      <div className="stack"><Panel><div className="inner"><span className="muted">Amount at risk</span><strong className="big-money">{money(item.risk_cents)}</strong><p>Filing deadline <strong>{data.deadline}</strong></p><Link className="button primary" href={"/cases/"+id+"/review"}>Open review <ArrowRight size={16}/></Link></div></Panel>
      <Panel><div className="inner"><h2>Supporting evidence</h2><ClaimFormViewer claimId={item.claim_id}/>{docs.error&&<ErrorText error={docs.error}/>}
        {docs.data?.documents.map(doc=><button className="doc" aria-pressed={evidence===doc.doc_id} onClick={()=>setEvidence(doc.doc_id)} key={doc.doc_id}><FileText size={17}/><span>{kindNames[doc.kind]??doc.kind.replaceAll("_"," ")}<small>{doc.doc_id}</small></span><ArrowUpRight size={14}/></button>)}
        {!docs.data?.documents.length&&<p className="muted">No supporting documents available.</p>}
        {selected&&<DocumentView document={selected} claim={data}/>}</div></Panel></div>
    </div></>}
  </>;
}

const kindNames:Record<string,string> = {claim_form:"Claim form",remittance:"Remittance advice",authorization:"Authorization letter",requisition:"Lab requisition",contract:"Payer contract",result:"Lab result report",submission_receipt:"Submission receipt",coverage:"Eligibility record",policy:"Payer policy",clinical_record:"Clinical record"};

function CaseStatus({item,id}:{item:Detail;id:string}){
  const client=useQueryClient();
  const retry=useMutation({mutationFn:()=>api("workspace/cases/"+id+"/retry",undefined,{}),onSuccess:()=>{void client.invalidateQueries();}});
  const meaning:Record<string,string> = {
    queued:"Waiting for the Resolution agent.",investigating:"Agents are investigating or the independent check is running.",
    awaiting_approval:"Verified and waiting for an analyst (and a manager above $5,000).",paid:"The simulated payer decision recovered money.",
    closed:"The simulated payer upheld the denial; nothing was recovered.",rejected:"The independent check or a reviewer rejected this proposal.",
    blocked:"Investigation finished but could not be verified.",waiting:"Waiting on records before anything can be proposed.",
    manual:"No recovery is supported. A person should confirm the outcome.",no_action:"Nothing recoverable was found."};
  return <div className={"status-banner "+(stageTone[item.stage]??"neutral")} role="status">
    <div><strong>{item.stage_label}</strong><span>{meaning[item.stage]}</span>{item.note&&<small>{item.note}</small>}</div>
    {item.retryable&&<button disabled={retry.isPending} onClick={()=>retry.mutate()}>Retry investigation</button>}
    {retry.error&&<ErrorText error={retry.error as Error}/>}</div>;
}

function parseRecord(doc:Evidence){
  const [first,...rest]=doc.text.split("\n");
  const longFirst=first.length>60;
  const fields:[string,string][]=[], rows:string[]=[], notes:string[]=[];
  for(const line of (longFirst?[first,...rest]:rest)){
    const row=/^Line (\d+): (.*)$/.exec(line);
    if(row){rows.push(row[2]);continue;}
    const field=/^([^:.]{2,64}): (.+)$/.exec(line);
    if(field){fields.push([field[1],field[2]]);continue;}
    if(line.trim()) notes.push(line);
  }
  return {title:longFirst?kindNames[doc.kind]??doc.kind:first.replace(/^SYNTHETIC\s*/,""),fields,rows,notes};
}

const highlight=(label:string)=>/^(Documented diagnosis|Distinct specimen|Repeat test|Authorization number|Paid|Adjustment reason|Submission accepted)/.test(label);

function DocumentView({document:doc,claim}:{document:Evidence;claim:Claim}){
  const rec=parseRecord(doc);
  const lab=["claim_form","requisition","result","submission_receipt","coverage"].includes(doc.kind);
  const lines=rec.rows.map(r=>{const m=/^CPT (\S+), units (\d+), charge (USD [\d.,]+)$/.exec(r);return m?{cpt:m[1],units:m[2],charge:m[3]}:null;});
  const paid=rec.fields.find(([k])=>k==="Paid")?.[1];
  return <article className={"record record-"+doc.kind} aria-label={kindNames[doc.kind]??doc.kind}>
    <header className="record-head"><div><strong>{lab?"Bayview Diagnostics":payers[claim.payer]??claim.payer}</strong><small>{kindNames[doc.kind]??doc.kind}</small></div>
      <span className="record-stamp">SYNTHETIC</span></header>
    <h3>{rec.title}</h3>
    {doc.kind==="authorization"&&<p className="record-approved"><Check size={15}/> Approved on date of service</p>}
    {doc.kind==="remittance"&&paid&&<p className={"record-paid "+(/USD 0\.00$/.test(paid)?"zero":"")}>Paid {paid.replace("USD ","$")}</p>}
    <dl className="record-grid">{rec.fields.filter(([k])=>!(doc.kind==="authorization"&&k==="Status")).map(([k,v])=><div key={k} className={highlight(k)?"cited":""}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {lines.some(Boolean)&&<table className="record-table"><thead><tr><th>Line</th><th>CPT</th><th>Units</th><th className="numeric">Charge</th></tr></thead>
      <tbody>{lines.map((l,i)=>l&&<tr key={i}><td>{i+1}</td><td>{l.cpt}</td><td>{l.units}</td><td className="numeric">{l.charge.replace("USD ","$")}</td></tr>)}</tbody></table>}
    {rec.notes.map((n,i)=><p className="record-note" key={i}>{n}</p>)}
    <footer>{doc.doc_id} · synthetic record, no real patient information</footer>
  </article>;
}

function ReviewCard({role,caseId=heroId}:{role:Role;caseId?:string}){
  const verification=useQuery({queryKey:["verification",caseId],queryFn:()=>api<{integrity_ok:boolean;reviews:{proposal:{proposal_id:string;action:string;expected_recovery_usd:string};verification:{verdict:string;checks:{check_id:string;name:string;ok:boolean}[]}}[]}>("cases/"+caseId+"/verification")});
  const client=useQueryClient();
  const result=useQuery({queryKey:["case-review",caseId],queryFn:()=>api<{proposals:{id:string;payload:{investigation:unknown;plan:unknown};status:string;version:number;note:string}[];payer_decision:{payload:{outcome:string;recovered_cents:number}}|null}>("workspace/cases/"+caseId+"/review"),refetchInterval:3000});
  const act=useMutation({mutationFn:(body:{action:string;actor:string;role:Role;note?:string;version?:number})=>api("workspace/cases/"+caseId+"/review",role,body),onSuccess:()=>{client.invalidateQueries({queryKey:["case-review",caseId]});client.invalidateQueries();}});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p>Loading independent review…</p>;
  return <Panel><div className="inner"><h2>{caseId} · Independent verification</h2><p>{verification.data ? verification.data.reviews.map(r=>r.verification.verdict).join(" · ") : "Verification pending"}</p>{verification.data&&!verification.data.integrity_ok&&<p className="error">Verification integrity mismatch</p>}
    {verification.data?.reviews.map(r=><section key={r.proposal.proposal_id}><h3>{r.proposal.action.replaceAll("_"," ")} · {money(Number(r.proposal.expected_recovery_usd)*100)}</h3><ul>{r.verification.checks.map(c=><li key={c.check_id}>{c.ok?"Passed":"Needs attention"}: {c.name}</li>)}</ul></section>)}
    {verification.error&&<ErrorText error={verification.error}/>}
    {result.data.proposals.length===0&&<button onClick={()=>act.mutate({action:"create",actor:role,role})}>Create review from verified investigation</button>}
    {result.data.proposals.map(p=><section key={p.id}><h3>{p.id} · {states[p.status]??p.status}</h3><details><summary>Investigation proposal and evidence</summary><pre>{JSON.stringify(p.payload.plan,null,2)}</pre></details>
      <p>{p.note&&"Reviewer note: "+p.note}</p><label>Review note<input id={"note-"+p.id} defaultValue={p.note}/></label>
      {p.status==="pending"&&<><button onClick={()=>act.mutate({action:"approve",actor:role,role,version:p.version})}>Approve</button><button onClick={()=>act.mutate({action:"edit",actor:role,role,version:p.version,note:(document.getElementById("note-"+p.id) as HTMLInputElement)?.value})}>Save editor note</button><button onClick={()=>act.mutate({action:"reject",actor:role,role,version:p.version,note:(document.getElementById("note-"+p.id) as HTMLInputElement)?.value})}>Reject</button></>}
      {p.status==="needs_manager"&&role==="manager"&&<button onClick={()=>act.mutate({action:"approve",actor:role,role,version:p.version})}>Manager approve</button>}<button disabled={p.status!=="approved"||act.isPending} onClick={()=>act.mutate({action:"submit",actor:role,role,version:p.version})}>Submit to simulated payer</button></section>)}
    {result.data.payer_decision&&<p>Simulated payer: {result.data.payer_decision.payload.outcome} · recovered {money(result.data.payer_decision.payload.recovered_cents)}</p>}
    {act.error&&<ErrorText error={act.error as Error}/>}
  </div></Panel>;
}

function Audit({role,caseId=heroId}:{role:Role;caseId?:string}){
  const result=useQuery({queryKey:["audit",caseId],queryFn:()=>api<{integrity_ok:boolean;events:number;head_hash?:string}>("cases/"+caseId+"/audit")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>{caseId} audit chain</h2><p>{result.data?`${result.data.events} events · ${result.data.integrity_ok?"Integrity intact":"Integrity mismatch"}`:"Loading…"}</p></div></Panel>;
}
function ReviewInbox({role}:{role:Role}){
  const result=useQuery({queryKey:["reviews"],queryFn:()=>api<{items:{case_id:string;created_at:string}[]}>("workspace/reviews")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>Completed independent reviews</h2>{result.data?.items.map((r,i)=><p key={r.case_id+i}><Link href={"/cases/"+r.case_id+"/review"}>{r.case_id}</Link> · {r.created_at}</p>)}{!result.data?.items.length&&<p>No completed reviews yet. Run the investigation worker for queued cases.</p>}</div></Panel>;
}
type AgentInfo={name:string;port:number;role:string;summary:string;online:boolean;skills:string[];queued:number;running:number;parked:number;completed:number;failed:number;per_minute:number;recent:{task_id:string;state:string;case_id:string|null;skill:string|null}[];in_backend:boolean;reviews:number|null};
const taskTone:Record<string,string>={running:"blue",queued:"neutral",parked:"amber",completed:"green",failed:"red"};
function Agents(){
  const result=useQuery({queryKey:["agents"],refetchInterval:2000,queryFn:()=>api<{agents:AgentInfo[]}>("workspace/agents")});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p role="status">Loading agents…</p>;
  const by=Object.fromEntries(result.data.agents.map(a=>[a.name,a]));
  const busy=(n:string)=>(by[n]?.running??0)+(by[n]?.queued??0);
  const label=(n:string,text:string)=>text+(busy(n)?` · ${busy(n)} active`:"");
  const node=(id:string,text:string,x:number,y:number,agent?:string)=>({id,data:{label:agent?label(agent,text):text},position:{x,y},
    style:agent&&busy(agent)?{border:"1px solid #2f9e6b",background:"#e3f6ec"}:undefined});
  const nodes=[node("screen","Screening",0,90),node("router","Router",160,90),node("resolution","Resolution",330,90,"resolution"),
    node("coverage","Coverage",520,0,"coverage"),node("audit","Audit",520,90,"audit"),node("evidence","Evidence",520,180,"evidence"),
    node("validator","Validator",720,45,"validator"),node("critic","Critic",720,135,"critic"),node("human","Human approval",900,90)];
  const edge=(a:string,b:string)=>({id:a+b,source:a,target:b,animated:busy(a)>0||busy(b)>0});
  const edges=[edge("screen","router"),edge("router","resolution"),edge("resolution","coverage"),edge("resolution","audit"),edge("resolution","evidence"),
    edge("resolution","critic"),edge("critic","validator"),edge("validator","human")];
  return <>
    <Panel><div className="graph"><ReactFlow fitView nodes={nodes} edges={edges} nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}><Background/></ReactFlow></div></Panel>
    <div className="agent-grid">{result.data.agents.map(a=><Panel key={a.name}><div className="inner">
      <div className="agent-head"><h2>{a.name[0].toUpperCase()+a.name.slice(1)}</h2>
        <span className={"badge "+(a.in_backend?"blue":a.online?"green":"red")}>{a.in_backend?"In backend":a.online?"Online":"Offline"}</span></div>
      <p className="muted">{a.role} · {a.summary}</p>
      {a.reviews!==null?<p><strong>{count(a.reviews)}</strong> proposals reviewed</p>:
        <div className="agent-stats"><span><strong>{a.running}</strong>running</span><span><strong>{a.queued}</strong>queued</span><span><strong>{a.parked}</strong>parked</span>
          <span><strong>{count(a.completed)}</strong>done</span><span><strong>{a.failed}</strong>failed</span><span><strong>{a.per_minute}</strong>per min</span></div>}
      {a.recent.length>0&&<ul className="feed compact">{a.recent.map(t=><li key={t.task_id}>{t.case_id?<Link href={"/cases/"+t.case_id}>{t.case_id}</Link>:<span>—</span>}<span>{t.skill?.replaceAll("_"," ")}</span><span className={"badge "+(taskTone[t.state]??"neutral")}>{t.state}</span></li>)}</ul>}
    </div></Panel>)}</div></>;
}
function Learning(){
  const result=useQuery({queryKey:["learning"],queryFn:()=>api<{instructions:{agent:string;version:number;run_id:string}[];benchmarks:{run_id:string;payload:{accepted:boolean}}[]}>("workspace/learning")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>Instruction publications</h2>{result.data?.instructions.map(v=><p key={v.agent+v.version}>{v.agent} · version {v.version} · benchmark {v.run_id}</p>)}{!result.data?.instructions.length&&<p>No benchmark-approved instruction changes have been published. Agents use their versioned baseline instructions.</p>}<h3>Benchmark decisions</h3>{result.data?.benchmarks.map(b=><p key={b.run_id}>{b.run_id}: {b.payload.accepted?"Accepted":"Rejected"}</p>)}</div></Panel>;
}
function Trace({id}:{id:string}){
  const route=useQuery({queryKey:["routing",id],queryFn:()=>api<{task_id:string|null;attempts:number;status:string;state:string;last_error:string|null}>("workspace/routing/"+id)});
  if(route.error) return <ErrorText error={route.error}/>;
  const task=route.data?.task_id;
  return <Panel><div className="panel-heading"><h2><GitBranch size={18}/> Investigation handoff</h2><span>{route.data?.status?.replaceAll("_"," ")??(route.isPending?"Loading":"Waiting for worker")}</span></div>
    <div className="graph"><ReactFlow fitView nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
      nodes={[{id:"screen",data:{label:"Claim screening"},position:{x:0,y:0}},{id:"router",data:{label:"Routing outbox"},position:{x:210,y:0}},
      {id:"resolution",data:{label:task?"Resolution · assigned":"Resolution · pending"},position:{x:420,y:0}}]}
      edges={[{id:"a",source:"screen",target:"router"},{id:"b",source:"router",target:"resolution",animated:route.data?.state==="TASK_STATE_WORKING"}]}><Background/></ReactFlow></div>
    <div className="inner"><p>{task?"Task ID "+task:"The case is queued for the Resolution agent."}</p><p className="muted">{route.data?.last_error&&"Last error: "+route.data.last_error+". "}Investigation results are persisted with the case; independent checks appear in its review tab.</p></div></Panel>;
}
type Generation = {seed:number;requested:number;created:number;existing:number;flagged:number;case_id:string|null;status:string};
function Demo({role}:{role:Role}){
  const client=useQueryClient();
  const [amount,setAmount]=useState(100);
  const [seed,setSeed]=useState(42);
  const mutation=useMutation({
    mutationFn:(body:{count:number;seed:number})=>api<Generation>("workspace/generate",undefined,body),
    onSuccess:async()=>{await client.invalidateQueries();},
    onError:async()=>{await client.invalidateQueries();},
  });
  const busy=mutation.isPending;
  return <><Heading title="Generate synthetic claims" description="Save claims and supporting documents to the shared database, then screen them for discrepancies."/>
    <Panel><form className="inner stack" onSubmit={e=>{e.preventDefault();mutation.mutate({count:amount,seed});}}>
      <label>Number of claims<input type="number" min={1} max={500} required value={amount} disabled={busy} onChange={e=>setAmount(Number(e.target.value))}/></label>
      <label>Dataset seed<input type="number" min={0} max={2147483647} required value={seed} disabled={busy} onChange={e=>setSeed(Number(e.target.value))}/></label>
      <p className="muted">Seed 42 includes the authorization and underpayment demonstration case. Repeat the same seed to reuse the same claims, or choose another seed for a new dataset.</p>
      <button className="primary" disabled={busy}>{busy?"Generating and screening…":"Generate claims"}</button>
      {mutation.error&&<><ErrorText error={mutation.error}/><p>Some claims may already have been saved. Retry with the same seed and count to finish without duplicates.</p></>}
      {mutation.data&&<div role="status"><p>{mutation.data.created} new claims saved · {mutation.data.existing} already present · {mutation.data.flagged} flagged cases.</p>
        <p>Screening is complete. Flagged cases are queued for investigation; the agent worker processes them separately.</p>
        <Link className="button" href="/claims">Open claims queue</Link>
        {mutation.data.case_id&&<Link className="button primary" href={"/cases/"+mutation.data.case_id}>Open generated case</Link>}
      </div>}
    </form></Panel></>;
}
