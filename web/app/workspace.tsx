"use client";

import { useEffect, useState, type ReactNode } from "react";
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

const primary = [["/platform","Overview",LayoutDashboard],["/claims","Claims queue",ClipboardList],["/review","Review inbox",ShieldCheck],["/audit","Audit trail",ScrollText]] as const;
const secondary = [["/agents","Agents",Bot],["/learning","Learning",Sparkles],["/scoreboard","Scoreboard",Activity],["/demo","Demo console",FlaskConical]] as const;

function Shell({initialView}:{initialView:string[]}){
  const pathname=usePathname();
  const role:Role="analyst";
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
        <span className="muted">Shared workspace</span></div>
      </header>
      <main>
        {view==="platform" && <Overview/>}
        {view==="claims" && <Queue/>}
        {view==="cases" && id && <CaseView key={id} id={id} tab={tab} role={role}/>}
        {view==="review" && <><Heading title="Review inbox" description="Independent verification results from stored investigations."/><ReviewInbox role={role}/></>}
        {view==="audit" && <><Heading title="Audit trail" description="Integrity of persisted verification events."/><Audit role={role}/></>}
        {view==="demo" && <Demo role={role}/>}
        {view==="scoreboard" && <><Heading title="Scoreboard" description="Screening and recovery totals from the active database."/><Metrics/></>}
        {view==="agents" && <><Heading title="Agents" description="Inspect the investigation handoff for the demo case."/><Trace id="CASE-0042"/></>}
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
    <Heading title="Workspace overview" description="Screening and recovery activity for Bayview Diagnostics." action={<Link className="button primary" href="/claims">Open claims queue <ArrowRight size={17}/></Link>}/>
    <Metrics/>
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
  const [page,setPage]=useState(1);
  const [pageInput,setPageInput]=useState("1");
  const goToPage=(value:number)=>{setPage(value);setPageInput(String(value));};
  const params=new URLSearchParams({sort,limit:compact?"4":"25",...(payer?{payer}:{}),...(priority?{priority}:{}),page:String(page),...advanced});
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
      <><div className="table-scroll"><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Flag</th><th scope="col">Priority</th><th scope="col">Filing deadline</th><th scope="col" className="numeric">At risk</th></tr></thead>
      <tbody>{result.data.items.map(item=><tr key={item.case_id}><td><Link className="case-link" href={"/cases/"+item.case_id}>{item.case_id}</Link><small>{item.claim_id}</small></td><td>{payers[item.payer]??item.payer}</td><td>{item.reasons.map(rulesFor).join(" · ")}</td>
        <td><span className={item.priority==="P0"?"badge amber":"badge neutral"}>{item.priority==="P0"?"Urgent":"Standard"}</span></td><td>{item.deadline}</td><td className="numeric"><strong>{money(item.risk_cents)}</strong></td></tr>)}</tbody></table></div>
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
    <Heading title={id} description={item.claim_id+" · "+(payers[data.payer]??data.payer)} action={<span className="badge amber">{item.priority==="P0"?"Urgent":"Flagged for investigation"}</span>}/>
    <div className="tabs"><Link aria-current={!tab?"page":undefined} href={"/cases/"+id}>Investigation</Link><Link aria-current={tab==="trace"?"page":undefined} href={"/cases/"+id+"/trace"}>Agent trace</Link>
      <Link aria-current={tab==="review"?"page":undefined} href={"/cases/"+id+"/review"}>Review</Link></div>
    {tab==="trace"?<Trace id={id}/>:tab==="review"?<ReviewCard role={role} caseId={id}/>:<>
    <div className="case-layout">
      <Panel><div className="panel-heading"><h2>Claim lines</h2><span>Service {data.dos}</span></div><div className="table-scroll"><table><thead><tr><th scope="col">CPT</th><th scope="col">Adjustment</th><th scope="col" className="numeric">Expected</th><th scope="col" className="numeric">Paid</th><th scope="col" className="numeric">Shortfall</th></tr></thead>
      <tbody>{data.lines.map(line=>{const expected=Math.max(0,line.rate*line.units-line.patient);return <tr key={line.id}><td><strong>{line.cpt}</strong><small>{line.id}</small></td><td>{line.carc?"CARC "+line.carc:"—"}</td><td className="numeric">{money(expected)}</td><td className="numeric">{line.paid===null?"Pending":money(line.paid)}</td><td className="numeric"><strong>{money(Math.max(0,expected-(line.paid??0)))}</strong></td></tr>;})}</tbody></table></div>
      <div className="inner"><h2>Screening findings</h2>{item.reasons.map(f=><div className="finding" key={f.rule+f.line_id}><span className="badge neutral">{f.rule}</span><strong>{rulesFor(f.rule)}</strong><small>{f.line_id}</small></div>)}</div></Panel>
      <div className="stack"><Panel><div className="inner"><span className="muted">Amount at risk</span><strong className="big-money">{money(item.risk_cents)}</strong><p>Filing deadline <strong>{data.deadline}</strong></p><Link className="button primary" href={"/cases/"+id+"/review"}>Open review <ArrowRight size={16}/></Link></div></Panel>
      <Panel><div className="inner"><h2>Supporting evidence</h2>{docs.error&&<ErrorText error={docs.error}/>}
        {docs.data?.documents.map(doc=><button className="doc" aria-pressed={evidence===doc.doc_id} onClick={()=>setEvidence(doc.doc_id)} key={doc.doc_id}><FileText size={17}/><span>{doc.kind==="contract"?"Payer contract":doc.kind==="authorization"?"Authorization letter":doc.kind.replaceAll("_"," ")}<small>{doc.doc_id}</small></span><ArrowUpRight size={14}/></button>)}
        {!docs.data?.documents.length&&<p className="muted">No supporting documents available.</p>}
        {selected&&<div className="document-preview"><small>{selected.doc_id}</small><p>{selected.text.split("\n")[0]}<br/><mark>{selected.text.split("\n").slice(1).join("\n")}</mark></p></div>}</div></Panel></div>
    </div></>}
  </>;
}

function ReviewCard({role,caseId="CASE-0042"}:{role:Role;caseId?:string}){
  const result=useQuery({queryKey:["verification",caseId],queryFn:()=>api<{reviews:{proposal:{proposal_id:string;action:string;expected_recovery_usd:string};verification:{verdict:string;checks:{check_id:string;name:string;ok:boolean}[]}}[];integrity_ok:boolean}>("cases/"+caseId+"/verification")});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p>Loading independent review…</p>;
  return <Panel><div className="inner"><h2>{caseId} · Independent verification</h2>
    <p>Stored record integrity: {result.data.integrity_ok?"Intact":"Mismatch — do not use this review"}</p>
    {result.data.reviews.map(r=><section key={r.proposal.proposal_id}><h3>{r.proposal.action.replaceAll("_"," ")} · {r.verification.verdict.replaceAll("_"," ")}</h3>
      <p>{money(Number(r.proposal.expected_recovery_usd)*100)} proposed recovery</p>
      <ul>{r.verification.checks.map(c=><li key={c.check_id}>{c.ok?"Passed":"Needs attention"}: {c.name}</li>)}</ul></section>)}
    <p>Human approval and payer submission are not enabled in the shared workflow.</p>
  </div></Panel>;
}

function Audit({role,caseId="CASE-0042"}:{role:Role;caseId?:string}){
  const result=useQuery({queryKey:["audit",caseId],queryFn:()=>api<{integrity_ok:boolean;events:number;head_hash?:string}>("cases/"+caseId+"/audit")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>{caseId} audit chain</h2><p>{result.data?`${result.data.events} events · ${result.data.integrity_ok?"Integrity intact":"Integrity mismatch"}`:"Loading…"}</p></div></Panel>;
}
function ReviewInbox({role}:{role:Role}){
  const result=useQuery({queryKey:["reviews"],queryFn:()=>api<{items:{case_id:string;created_at:string}[]}>("workspace/reviews")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>Completed independent reviews</h2>{result.data?.items.map((r,i)=><p key={r.case_id+i}><Link href={"/cases/"+r.case_id+"/review"}>{r.case_id}</Link> · {r.created_at}</p>)}{!result.data?.items.length&&<p>No completed reviews yet. Run the investigation worker for queued cases.</p>}</div></Panel>;
}
function Learning(){
  const result=useQuery({queryKey:["learning"],queryFn:()=>api<{instructions:{agent:string;version:number;run_id:string}[];benchmarks:{run_id:string;payload:{accepted:boolean}}[]}>("workspace/learning")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <Panel><div className="inner"><h2>Instruction publications</h2>{result.data?.instructions.map(v=><p key={v.agent+v.version}>{v.agent} · version {v.version} · benchmark {v.run_id}</p>)}{!result.data?.instructions.length&&<p>No benchmark-approved instruction changes have been published. Agents use their versioned baseline instructions.</p>}<h3>Benchmark decisions</h3>{result.data?.benchmarks.map(b=><p key={b.run_id}>{b.run_id}: {b.payload.accepted?"Accepted":"Rejected"}</p>)}</div></Panel>;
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
    <div className="inner"><p>{task?"Task ID "+task:"The case is queued for the Resolution agent."}</p><p className="muted">Investigation results are persisted with the case; independent checks appear in its review tab.</p></div></Panel>;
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
      <p className="muted">Seed 42 includes the featured CASE-0042. Repeat the same seed to reuse the same claims, or choose another seed for a new dataset.</p>
      <button className="primary" disabled={busy}>{busy?"Generating and screening…":"Generate claims"}</button>
      {mutation.error&&<><ErrorText error={mutation.error}/><p>Some claims may already have been saved. Retry with the same seed and count to finish without duplicates.</p></>}
      {mutation.data&&<div role="status"><p>{mutation.data.created} new claims saved · {mutation.data.existing} already present · {mutation.data.flagged} flagged cases.</p>
        <p>Screening is complete. Flagged cases are queued for investigation; the agent worker processes them separately.</p>
        <Link className="button" href="/claims">Open claims queue</Link>
        {mutation.data.case_id&&<Link className="button primary" href={"/cases/"+mutation.data.case_id}>Open generated case</Link>}
      </div>}
    </form></Panel></>;
}
