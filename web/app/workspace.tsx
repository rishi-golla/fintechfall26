"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUpRight, Bot, Check, ChevronDown, CircleDollarSign, ClipboardList, Database, FileText, FlaskConical, GitBranch, LayoutDashboard, ListFilter, Radio, ScrollText, ShieldCheck, Sparkles } from "lucide-react";
import { Background, ReactFlow } from "@xyflow/react";

type Role = "analyst" | "manager";
type Case = {case_id:string; claim_id:string; payer:string; priority:string; risk_cents:number; deadline:string; reasons:string[]};
type Finding = {rule:string; line_id:string; cents:number; evidence_refs:string[]};
type Detail = Omit<Case,"reasons"> & {reasons:Finding[]};
type Line = {id:string; cpt:string; units:number; rate:number; patient:number; paid:number|null; carc:string};
type Claim = {payer:string; deadline:string; dos:string; lines:Line[]};
type Evidence = {doc_id:string; kind:string; text:string};
type Review = {proposal:{proposal_id:string; case_id:string; state:string; version:number; recovery:number; deadline:string; editor:string|null; note:string};
  payer:{outcome:string; recovered_cents:number}|null; events:{version:number;actor:string;decision:string}[]};

const payers:Record<string,string> = {"golden-state":"Golden State Health Plan","pacific-shield":"Pacific Shield","medicare-sim":"Medicare (simulated)","calcare-medicaid":"CalCare Medicaid"};
const rules:Record<string,string> = {"R-01":"Denied line","R-02":"Underpayment","R-03":"Partial denial","R-04":"Bundling","R-05":"Authorization on file","R-06":"Supporting diagnosis","R-07":"Repeat test","R-08":"Timely filing","R-09":"Secondary coverage","R-10":"Missing remit","R-11":"Filing deadline"};
const states:Record<string,string> = {needs_analyst:"Needs analyst",needs_manager:"Needs manager",approved:"Approved for submission",closed:"Closed",rejected:"Rejected"};
const money = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);
const hero = "/cases/CASE-0042";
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

const primary = [["/","Overview",LayoutDashboard],["/claims","Claims queue",ClipboardList],["/review","Review inbox",ShieldCheck],["/audit","Audit trail",ScrollText]] as const;
const secondary = [["/agents","Agents",Bot],["/learning","Learning",Sparkles],["/scoreboard","Scoreboard",Activity],["/demo","Demo console",FlaskConical]] as const;

function Shell({initialView}:{initialView:string[]}){
  const pathname=usePathname();
  const [role,setRole]=useState<Role>("analyst");
  const [live,setLive]=useState(false);
  const client=useQueryClient();
  useEffect(()=>{
    const stream=new EventSource("/api/stream");
    stream.addEventListener("workspace.updated",()=>{setLive(true);void client.invalidateQueries();});
    stream.onerror=()=>setLive(false);
    const interval=window.setInterval(()=>{if(stream.readyState!==EventSource.OPEN) void client.invalidateQueries();},5000);
    return ()=>{stream.close();window.clearInterval(interval);};
  },[client]);
  const [view,id,tab]=pathname?.split("/").filter(Boolean) ?? initialView;
  const active=view==="cases"?"/claims":"/"+(view??"");
  const nav=(links:typeof primary | typeof secondary)=>links.map(([url,label,Icon])=>
    <Link key={url} href={url} aria-current={active===url?"page":undefined}><Icon size={17}/>{label}</Link>);
  return <div className="shell">
    <aside className="sidebar">
      <Link href="/" className="brand"><span className="logomark"><Activity size={20}/></span>ClaimForge</Link>
      <div className="org"><span className="org-mark">B</span><span>Bayview Diagnostics<small>Lab operations</small></span></div>
      <nav aria-label="Workspace navigation"><p>Workspace</p>{nav(primary)}<p>Platform</p>{nav(secondary)}</nav>
      <div className="side-foot"><Database size={16}/> Synthetic workspace</div>
    </aside>
    <div className="main-column">
      <header className="top"><span>Workspace <span className="slash">/</span> {([...primary,...secondary].find(([url])=>url===active)?.[1])??"Overview"}</span>
        <div className="top-right"><span className="connection"><Radio size={15}/>{live?"Live updates":"Polling"}</span>
        <label className="role"><span>Demo role</span><select aria-label="Demo role" value={role} onChange={e=>setRole(e.target.value as Role)}><option value="analyst">Analyst</option><option value="manager">Manager</option></select><ChevronDown size={13}/></label></div>
      </header>
      <main>
        {!view && <Overview/>}
        {view==="claims" && <Queue/>}
        {view==="cases" && id && <CaseView key={id} id={id} tab={tab} role={role}/>}
        {view==="review" && <><Heading title="Review inbox" description="Approve, reject, or return the proposed appeal with a note."/><ReviewCard role={role}/></>}
        {view==="audit" && <><Heading title="Audit trail" description="Recorded decisions for the demo proposal."/><Audit role={role}/></>}
        {view==="demo" && <Demo role={role}/>}
        {view==="scoreboard" && <><Heading title="Scoreboard" description="Screening and recovery totals from the active database."/><Metrics/></>}
        {view==="agents" && <><Heading title="Agents" description="Inspect the investigation handoff for the demo case."/><Trace id="CASE-0042"/></>}
        {view==="learning" && <><Heading title="Learning" description="Scoped lessons and instruction revisions."/><Panel><p>Learning history is unavailable in this workspace. It requires the learning API and benchmark store.</p></Panel></>}
        {!(!view||["claims","review","audit","demo","scoreboard","agents","learning"].includes(view)||(view==="cases"&&id)) && <Heading title="Page unavailable" description="Open the claims queue to return to the workspace."/>}
      </main>
    </div>
  </div>;
}

function Heading({title,description,action}:{title:string;description?:string;action?:ReactNode}){
  return <div className="heading"><div><h1>{title}</h1>{description&&<p>{description}</p>}</div>{action}</div>;
}

function Panel({children}:{children:ReactNode}){return <section className="panel">{children}</section>;}
function ErrorText({error}:{error:Error}){return <p className="error" role="alert">{error.message}</p>;}
function Metrics(){
  const overview=useQuery({queryKey:["overview"],queryFn:()=>api<{claims:number;cases:number;risk_cents:number;urgent:number|null;recovered_cents:number}>("workspace/overview")});
  if(overview.error) return <ErrorText error={overview.error}/>;
  if(!overview.data) return <p role="status">Loading totals…</p>;
  const data=overview.data;
  const tiles=[["Total claims",count(data.claims),Database],["Flagged cases",count(data.cases),ClipboardList],["At risk",money(data.risk_cents),Activity],
    ["Recovered",money(data.recovered_cents),CircleDollarSign]] as const;
  return <div className="tiles">{tiles.map(([label,value,Icon])=><div className="tile" key={label}><span><Icon size={17}/>{label}</span><strong>{value}</strong></div>)}</div>;
}
function Overview(){
  return <>
    <section className="hero"><div className="hero-content"><small>Revenue recovery</small><h1>Find what your lab<br/>is owed.</h1><p>Investigate denials and underpayments with the contract, remittance, and evidence in one place.</p><Link className="button hero-button" href="/claims">Open claims queue <ArrowRight size={17}/></Link></div>
    <div className="hero-case"><span><ShieldCheck size={18}/> Featured investigation</span><strong>CASE-0042</strong><p>Authorization denial and contract underpayment</p><Link href={hero}>Open case <ArrowUpRight size={16}/></Link></div></section>
    <h2 className="section-title">Workspace totals</h2><Metrics/>
    <div className="section-intro"><div><h2>Priority cases</h2><p>Start with filing deadlines and dollars at risk.</p></div><Link href="/claims">View all cases <ArrowRight size={15}/></Link></div>
    <Queue compact/>
  </>;
}

function Queue({compact=false}:{compact?:boolean}){
  const [payer,setPayer]=useState("");
  const [priority,setPriority]=useState("");
  const [sort,setSort]=useState("priority");
  const [advanced,setAdvanced]=useState<Record<string,string>>({});
  const [pages,setPages]=useState<string[]>([""]);
  const cursor=pages.at(-1)??"";
  const params=new URLSearchParams({sort,limit:compact?"4":"25",...(payer?{payer}:{}),...(priority?{priority}:{}),...(cursor?{cursor}:{}),...advanced});
  const result=useQuery({queryKey:["cases",params.toString()],staleTime:0,queryFn:()=>api<{items:Case[];next_cursor:string|null}>("cases?"+params)});
  return <>
    {!compact&&<Heading title="Claims queue" description="Triage screened claims by payer, urgency, and potential recovery." action={<Link className="button primary" href={hero}>Open demo case <ArrowUpRight size={16}/></Link>}/>}
    <Panel>
      {!compact&&<div className="filters"><div className="filter-icon"><ListFilter size={17}/></div><label>Payer<select aria-label="Payer" value={payer} onChange={e=>{setPayer(e.target.value);setPages([""]);}}><option value="">All payers</option>{Object.entries(payers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label>Priority<select aria-label="Priority" value={priority} onChange={e=>{setPriority(e.target.value);setPages([""]);}}><option value="">All priorities</option><option value="P0">Urgent</option><option value="P1">Standard</option></select></label>
      <label>Sort by<select aria-label="Sort by" value={sort} onChange={e=>{setSort(e.target.value);setPages([""]);}}><option value="priority">Priority</option><option value="risk">Dollars at risk</option></select></label></div>}
      {!compact&&<details className="more-filters"><summary>More filters{Object.keys(advanced).length ? ` (${Object.keys(advanced).length})` : ""}</summary>
        <form className="filters" onSubmit={e=>{
          e.preventDefault();const data=new FormData(e.currentTarget);
          const values=Object.fromEntries([...data].filter(([,value])=>String(value).trim()).map(([key,value])=>[key,String(value).trim()]));
          for(const field of ["min_cents","max_cents"]) if(values[field]) values[field]=String(Math.round(Number(values[field])*100));
          setAdvanced(values);setPages([""]);
        }}>
          <label>CPT<input name="cpt" maxLength={5} /></label>
          <label>CARC<input name="carc" maxLength={4} /></label>
          <label>Screen reason<select name="reason"><option value="">All reasons</option>{Object.entries(rules).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label>Routing status<select name="routing"><option value="">Any status</option><option value="queued">Queued</option><option value="assigned">Assigned</option></select></label>
          <label>Minimum at risk ($)<input name="min_cents" type="number" min="0" step=".01"/></label>
          <label>Maximum at risk ($)<input name="max_cents" type="number" min="0" step=".01"/></label>
          <label>Due by<input name="due_by" type="date"/></label>
          <button className="primary">Apply filters</button>
          <button type="reset" onClick={()=>{setAdvanced({});setPages([""]);}}>Clear</button>
        </form>
      </details>}
      {result.error?<ErrorText error={result.error}/>:!result.data?<p className="message" role="status">Loading claims…</p>:
      <><div className="table-scroll"><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Flag</th><th scope="col">Priority</th><th scope="col">Filing deadline</th><th scope="col" className="numeric">At risk</th></tr></thead>
      <tbody>{result.data.items.map(item=><tr key={item.case_id}><td><Link className="case-link" href={"/cases/"+item.case_id}>{item.case_id}</Link><small>{item.claim_id}</small></td><td>{payers[item.payer]??item.payer}</td><td>{item.reasons.map(rulesFor).join(" · ")}</td>
        <td><span className={item.priority==="P0"?"badge amber":"badge neutral"}>{item.priority==="P0"?"Urgent":"Standard"}</span></td><td>{item.deadline}</td><td className="numeric"><strong>{money(item.risk_cents)}</strong></td></tr>)}</tbody></table></div>
      {!result.data.items.length&&<p className="message">No cases match these filters.</p>}
      {!compact&&<div className="pager"><button disabled={pages.length===1} onClick={()=>setPages(p=>p.slice(0,-1))}><ArrowLeft size={14}/> Previous</button><span>Page {pages.length}</span><button disabled={!result.data.next_cursor} onClick={()=>setPages(p=>[...p,result.data!.next_cursor!])}>Next <ArrowRight size={14}/></button></div>}</>}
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
    <Heading title={id} description={item.claim_id+" · "+(payers[data.payer]??data.payer)} action={<span className="badge amber">{item.priority==="P0"?"Urgent":"Flagged for investigation"}</span>}/>
    <div className="tabs"><Link aria-current={!tab?"page":undefined} href={"/cases/"+id}>Investigation</Link><Link aria-current={tab==="trace"?"page":undefined} href={"/cases/"+id+"/trace"}>Agent trace</Link>
      {id==="CASE-0042"&&<Link aria-current={tab==="review"?"page":undefined} href={hero+"/review"}>Review</Link>}</div>
    {tab==="trace"?<Trace id={id}/>:tab==="review"&&id==="CASE-0042"?<ReviewCard role={role}/>:<>
    <div className="case-layout">
      <Panel><div className="panel-heading"><h2>Claim lines</h2><span>Service {data.dos}</span></div><div className="table-scroll"><table><thead><tr><th scope="col">CPT</th><th scope="col">Adjustment</th><th scope="col" className="numeric">Expected</th><th scope="col" className="numeric">Paid</th><th scope="col" className="numeric">Shortfall</th></tr></thead>
      <tbody>{data.lines.map(line=>{const expected=Math.max(0,line.rate*line.units-line.patient);return <tr key={line.id}><td><strong>{line.cpt}</strong><small>{line.id}</small></td><td>{line.carc?"CARC "+line.carc:"—"}</td><td className="numeric">{money(expected)}</td><td className="numeric">{line.paid===null?"Pending":money(line.paid)}</td><td className="numeric"><strong>{money(Math.max(0,expected-(line.paid??0)))}</strong></td></tr>;})}</tbody></table></div>
      <div className="inner"><h2>Screening findings</h2>{item.reasons.map(f=><div className="finding" key={f.rule+f.line_id}><span className="badge neutral">{f.rule}</span><strong>{rulesFor(f.rule)}</strong><small>{f.line_id}</small></div>)}</div></Panel>
      <div className="stack"><Panel><div className="inner"><span className="muted">Amount at risk</span><strong className="big-money">{money(item.risk_cents)}</strong><p>Filing deadline <strong>{data.deadline}</strong></p>{id==="CASE-0042"&&<Link className="button primary" href={hero+"/review"}>Open review <ArrowRight size={16}/></Link>}</div></Panel>
      <Panel><div className="inner"><h2>Supporting evidence</h2>{docs.error&&<ErrorText error={docs.error}/>}
        {docs.data?.documents.map(doc=><button className="doc" aria-pressed={evidence===doc.doc_id} onClick={()=>setEvidence(doc.doc_id)} key={doc.doc_id}><FileText size={17}/><span>{doc.kind==="contract"?"Payer contract":doc.kind==="authorization"?"Authorization letter":doc.kind.replaceAll("_"," ")}<small>{doc.doc_id}</small></span><ArrowUpRight size={14}/></button>)}
        {!docs.data?.documents.length&&<p className="muted">No supporting documents available.</p>}
        {selected&&<div className="document-preview"><small>{selected.doc_id}</small><p>{selected.text.split("\n")[0]}<br/><mark>{selected.text.split("\n").slice(1).join("\n")}</mark></p></div>}</div></Panel></div>
    </div></>}
  </>;
}

function ReviewCard({role}:{role:Role}){
  const client=useQueryClient();
  const [note,setNote]=useState("");
  const status=useQuery({queryKey:["review",role],queryFn:()=>api<Review>("reviews/PROP-0042",role)});
  const mutation=useMutation({mutationFn:(decision:string)=>decision==="submit"?api("payer-sim/submissions",role,{proposal_id:"PROP-0042"}):
    api("reviews/PROP-0042/decision",role,{decision,version:status.data?.proposal.version,note}),
    onSuccess:async()=>{setNote("");await client.invalidateQueries();}});
  if(status.error) return <ErrorText error={status.error}/>;
  if(!status.data) return <p role="status">Loading proposal…</p>;
  const {proposal,payer,events}=status.data;
  const editing=["needs_analyst","needs_manager"].includes(proposal.state);
  const canApprove=proposal.state==="needs_"+role&&!events.some(e=>e.actor===role&&e.decision==="edit");
  return <div className="case-layout"><Panel><div className="inner">
    <div className="review-head"><div><span className="muted">Demo appeal · {proposal.proposal_id}</span><h2>{proposal.case_id}</h2></div><span className={proposal.state==="closed"?"badge teal":"badge amber"}>{states[proposal.state]}</span></div>
    <strong className="big-money">{money(proposal.recovery)}</strong><p>Requested recovery</p>
    <p>Review the authorization and contracted rate before approving the appeal.</p>
    <Link href={hero}>Open claim evidence <ArrowUpRight size={15}/></Link>
    {proposal.note&&<p className="notice">Review note: {proposal.note}</p>}
    {editing&&<label className="review-note">Review note <span>(required for edits and rejection)</span><textarea value={note} onChange={e=>setNote(e.target.value)} rows={3}/></label>}
    <div className="actions">
      {editing&&<><button className="primary" disabled={!canApprove||mutation.isPending} onClick={()=>mutation.mutate("approve")}>Approve as {role}</button>
        <button disabled={!note.trim()||mutation.isPending} onClick={()=>mutation.mutate("edit")}>Save edit</button><button disabled={!note.trim()||mutation.isPending} onClick={()=>mutation.mutate("reject")}>Reject</button></>}
      {proposal.state==="approved"&&<button className="primary" disabled={mutation.isPending} onClick={()=>mutation.mutate("submit")}>Submit to simulated payer <ArrowRight size={16}/></button>}
    </div>
    {mutation.error&&<ErrorText error={mutation.error}/>}
    {payer&&<div className="result" role="status"><Check size={20}/><div><strong>{payer.outcome==="overturned"?"Payer overturned the denial":"Payer upheld the denial"}</strong><p>{money(payer.recovered_cents)} recovered in simulation</p></div></div>}
    </div></Panel><Panel><div className="inner"><h2>Approval sequence</h2><ol className="steps"><li>Analyst reviews the recommendation.</li><li>Independent manager approves recovery above $5,000.</li><li>Approved appeal goes to the simulated payer.</li></ol><p className="muted">Version {proposal.version} · Due {proposal.deadline}</p></div></Panel></div>;
}

function Audit({role}:{role:Role}){
  const status=useQuery({queryKey:["review",role],queryFn:()=>api<Review>("reviews/PROP-0042",role)});
  if(status.error) return <ErrorText error={status.error}/>;
  if(!status.data) return <p role="status">Loading decisions…</p>;
  return <Panel><div className="inner"><h2>CASE-0042 decisions</h2>{status.data.events.length?<ol className="steps">{status.data.events.map(event=><li key={event.version}><strong>{event.actor}</strong> · {event.decision} <small>Version {event.version}</small></li>)}</ol>:<p>No decisions have been recorded.</p>}</div></Panel>;
}
function Trace({id}:{id:string}){
  const route=useQuery({queryKey:["routing",id],queryFn:()=>api<{task_id:string|null;attempts:number}>("workspace/routing/"+id)});
  if(route.error) return <ErrorText error={route.error}/>;
  const task=route.data?.task_id;
  return <Panel><div className="panel-heading"><h2><GitBranch size={18}/> Investigation handoff</h2><span>{task?"Task assigned":route.isPending?"Loading":"Waiting for worker"}</span></div>
    <div className="graph"><ReactFlow fitView nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
      nodes={[{id:"screen",data:{label:"Claim screening"},position:{x:0,y:0}},{id:"router",data:{label:"Routing outbox"},position:{x:210,y:0}},
      {id:"resolution",data:{label:task?"Resolution · assigned":"Resolution · pending"},position:{x:420,y:0}}]}
      edges={[{id:"a",source:"screen",target:"router"},{id:"b",source:"router",target:"resolution",animated:!!task}]}><Background/></ReactFlow></div>
    <div className="inner"><p>{task?"Task ID "+task:"The case is queued for the Resolution agent."}</p><p className="muted">Detailed specialist artifacts require the agent trace API.</p></div></Panel>;
}
function Demo({role}:{role:Role}){
  const client=useQueryClient();
  const [preset,setPreset]=useState("underpayment");
  const mutation=useMutation({mutationFn:()=>api<{claim_id:string;case_id:string|null}>("demo/scenarios",role,{preset}),onSuccess:()=>client.invalidateQueries()});
  const run=(e:FormEvent)=>{e.preventDefault();mutation.mutate();};
  return <><Heading title="Demo console" description="Generate a synthetic claim and run screening." action={<Link className="button primary" href={hero}>Open original hero <ArrowUpRight size={16}/></Link>}/>
    <Panel><form className="inner stack" onSubmit={run}><label>Scenario<select value={preset} onChange={e=>setPreset(e.target.value)}><option value="underpayment">Underpayment</option><option value="authorization">Missing authorization</option><option value="medical_necessity">Medical necessity</option><option value="bundling">Bundling</option><option value="clean">Clean payment</option></select></label><button className="primary" disabled={mutation.isPending}>Run scenario <ArrowDownRight size={16}/></button>
    {mutation.error&&<ErrorText error={mutation.error}/>}
    {mutation.data&&<p role="status">{mutation.data.case_id?<Link href={"/cases/"+mutation.data.case_id}>Open {mutation.data.case_id} <ArrowUpRight size={16}/></Link>:mutation.data.claim_id+" screened clean. No case created."}</p>}</form></Panel></>;
}
