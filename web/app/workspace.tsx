"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, FileText, Filter, X } from "lucide-react";
import { ClaimFormViewer } from "./claim-forms/ClaimFormViewer";
import { renderRemittance } from "./claim-forms/remittance";
import { renderDispute, titles as disputeTitles, type Finding as Argument, type Sent } from "./claim-forms/dispute";
import type { ClaimFormData } from "./claim-forms/templates";
import { CountUp, Rise, gsap, useEntrance, useGSAP, useRise, useThumb } from "./motion";

type Case = {status:string;stage:string;stage_label:string;case_id:string; claim_id:string; payer:string; priority:string; risk_cents:number; deadline:string; reasons:string[]};
type Finding = {rule:string; line_id:string; cents:number; evidence_refs:string[]};
type Detail = Omit<Case,"reasons"> & {reasons:Finding[];note:string|null;retryable:boolean;recovered_cents:number};
type Line = {id:string; cpt:string; units:number; rate:number; patient:number; paid:number|null; carc:string};
type Claim = {id:string;patient_id:string;payer:string; deadline:string; dos:string; lines:Line[]};
type Evidence = {doc_id:string; kind:string; text:string};
type Totals = {claims:number;cases:number;risk_cents:number;urgent:number|null;recovered_cents:number;stages:Record<string,number>;stage_cents?:Record<string,number>};

const payers:Record<string,string> = {"golden-state":"Golden State Health Plan","pacific-shield":"Pacific Shield Insurance","medicare-sim":"Senior Health Program","calcare-medicaid":"CalCare Community Plan"};
const rules:Record<string,string> = {"R-01":"Denied line","R-02":"Underpayment","R-03":"Partial denial","R-04":"Bundling","R-05":"Authorization on file","R-06":"Supporting diagnosis","R-07":"Repeat test","R-08":"Timely filing","R-09":"Secondary coverage","R-10":"Missing remit","R-11":"Filing deadline"};
const stageNames:Record<string,string> = {queued:"Queued",investigating:"Investigating",paid:"Paid",closed:"Closed, nothing recovered",rejected:"Not submitted",blocked:"Blocked",waiting:"Waiting on records",no_action:"No action needed"};
const stageTone:Record<string,string> = {paid:"green",blocked:"red",rejected:"red",waiting:"amber",queued:"neutral",investigating:"blue",closed:"neutral",no_action:"neutral"};
const stageOrder=["queued","investigating","paid","rejected","blocked","waiting","no_action","closed"];
const money = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);
// Summary figures read better in whole dollars; claim lines keep their cents.
const dollars = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0}).format(cents/100);
const count = (n:number) => n.toLocaleString("en-US");

async function api<T>(path:string, body?:unknown):Promise<T>{
  const response = await fetch("/api/"+path, {cache:"no-store", method:body ? "POST":"GET",
    headers:body ? {"Content-Type":"application/json"}:{},
    body:body ? JSON.stringify(body):undefined});
  const value = await response.json();
  if(!response.ok) throw new Error(typeof value.detail==="string" ? value.detail : "The request could not be completed.");
  return value;
}

export function Workspace({initialView}:{initialView:string[]}){
  const [client] = useState(() => new QueryClient({defaultOptions:{queries:{retry:false,staleTime:2000}}}));
  return <QueryClientProvider client={client}><Shell initialView={initialView}/></QueryClientProvider>;
}

const sections = [["/platform","Home","home"],["/agents","Agents","agents"],["/claims","Cases","cases"],["/performance","Performance","performance"]] as const;
const subtitles:Record<string,string> = {claims:"Flagged claims, processed automatically",demo:"Bring a new batch of claims into the workspace"};
// One solid icon set, drawn here so the sidebar does not depend on outline icons.
const glyphs:Record<string,string> = {
  home:"M3 5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm10 0a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2zM3 17a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm10-4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2z",
  cases:"M4 4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zm9 0v5h5zM8 13h8v1.8H8zm0 4h6v1.8H8z",
  agents:"M12 2a3 3 0 0 1 1 5.8V10h5a2 2 0 0 1 2 2v2.2a3 3 0 1 1-2 0V12h-5v2.2a3 3 0 1 1-2 0V12H6v2.2a3 3 0 1 1-2 0V12a2 2 0 0 1 2-2h5V7.8A3 3 0 0 1 12 2z",
  performance:"M4 13h3.5v8H4zm6.2-6h3.6v14h-3.6zM16.5 3H20v18h-3.5z",
  demo:"M9 2h6v2h-1v5.2l5.4 9A2 2 0 0 1 17.7 21H6.3a2 2 0 0 1-1.7-2.8l5.4-9V4H9z",
};
function Glyph({name}:{name:string}){return <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d={glyphs[name]}/></svg>;}
const cap=(text:string)=>text[0].toUpperCase()+text.slice(1);
// Queue tabs group the recorded stages by how far processing has gone.
const groups = {
  all:{label:"All",stages:["queued","investigating","paid","closed","rejected","no_action","waiting","blocked"]},
  closed:{label:"Closed",stages:["paid","closed","rejected","no_action"]},
  progress:{label:"In progress",stages:["queued","investigating"]},
  waiting:{label:"Waiting",stages:["waiting","blocked"]},
} as const;
type Group = keyof typeof groups;
const caseTabs = [["","Summary"],["documents","Documents"],["verification","Verification"],["submission","Submission"],["history","History"]] as const;
const sumOf=(record:Record<string,number>|undefined,stages:readonly string[])=>stages.reduce((total,stage)=>total+(record?.[stage]??0),0);
const useTotals=()=>useQuery({queryKey:["overview"],refetchInterval:2000,queryFn:()=>api<Totals>("workspace/overview")});

function Shell({initialView}:{initialView:string[]}){
  const pathname=usePathname();
  const client=useQueryClient();
  const totals=useTotals();
  useEffect(()=>{
    // Poll the shared API until a durable change stream is available.
    const interval=window.setInterval(()=>{void client.invalidateQueries();},5000);
    return ()=>window.clearInterval(interval);

  },[client]);
  let [view,id,tab]=pathname?.split("/").filter(Boolean) ?? initialView;
  // Earlier addresses keep working after the sections were merged.
  if(view==="review") [view,id]=["claims","closed"];
  if(view==="audit") [view,id]=["claims",undefined as unknown as string];
  if(view==="learning") [view,id]=["agents","learning"];
  if(view==="scoreboard") view="performance";
  if(view==="cases") tab={review:"submission",approval:"submission",evidence:"documents",trace:"history"}[tab]??tab;
  const active=view==="cases"?"/claims":"/"+(view??"");
  const group=(view==="claims"&&id&&id in groups?id:"all") as Group;
  const title=view==="cases"&&id?id:view==="demo"?"Add claims":sections.find(([url])=>url===active)?.[1];
  const tabs:{href:string;label:string;current:boolean;count?:number}[]=
    view==="claims"?Object.entries(groups).map(([key,g])=>({href:"/claims/"+key,label:g.label,current:key===group,count:totals.data&&sumOf(totals.data.stages,g.stages)})):
    view==="cases"&&id?caseTabs.map(([key,label])=>({href:"/cases/"+id+(key&&"/"+key),label,current:(tab??"")===key})):
    view==="agents"?[{href:"/agents",label:"Live",current:id!=="learning"},{href:"/agents/learning",label:"Learning",current:id==="learning"}]:[];
  const sidebar=useRef<HTMLElement>(null);
  useGSAP(()=>{gsap.from(sidebar.current,{x:-24,autoAlpha:0,duration:.8,ease:"power3.out"});},{scope:sidebar});
  return <div className="shell">
    <aside className="sidebar" ref={sidebar}>
      <Link href="/" className="brand" aria-label="ClaimForge landing page"><img src="/claimforge.png" alt="ClaimForge"/></Link>
      <nav aria-label="Workspace navigation">{sections.map(([url,label,icon])=>
        <Link key={url} href={url} aria-current={active===url?"page":undefined}><Glyph name={icon}/>{label}</Link>)}</nav>
      <div className="side-foot"><Link href="/demo" aria-current={view==="demo"?"page":undefined}><Glyph name="demo"/>Add claims</Link></div>
    </aside>
    <div className="main-column">
      <header className="top"><div><h1>{title??"Page unavailable"}</h1>{subtitles[view]&&<p>{subtitles[view]}</p>}</div>
        {tabs.length>0&&<Tabs key={view} tabs={tabs}/>}
      </header>
      <main>
        {view==="platform" && <Home/>}
        {view==="claims" && <Queue key={group} group={group}/>}
        {view==="cases" && id && <CaseView key={id} id={id} tab={tab}/>}
        {view==="agents" && (id==="learning"?<Learning/>:<Agents/>)}
        {view==="performance" && <Performance/>}
        {view==="demo" && <Demo/>}
        {!title && <Panel><div className="inner"><p>Open the cases to return to the workspace.</p><Link className="button primary" href="/claims">Open cases</Link></div></Panel>}
      </main>
    </div>
  </div>;
}

function Tabs({tabs}:{tabs:{href:string;label:string;current:boolean;count?:number}[]}){
  const nav=useRef<HTMLElement>(null);
  useThumb(nav,tabs.map(t=>t.label+(t.current?"*":"")+(t.count??"")).join("|"));
  return <nav className="segmented" aria-label="Page sections" ref={nav}><span className="thumb" aria-hidden="true"/>{tabs.map(t=>
    <Link key={t.href} href={t.href} aria-current={t.current?"page":undefined}>{t.label}{t.count!==undefined&&<small>{count(t.count)}</small>}</Link>)}</nav>;
}

function Panel({children,title,action,className=""}:{children:ReactNode;title?:ReactNode;action?:ReactNode;className?:string}){
  const ref=useRef<HTMLElement>(null);
  useRise(ref);
  return <section className={"panel "+className} ref={ref}>{title&&<div className="panel-heading"><h2>{title}</h2>{action}</div>}{children}</section>;
}
function ErrorText({error}:{error:Error}){return <p className="error" role="alert">{error.message}</p>;}
type Board = {planted_claims:number;detected_claims:number;flagged_claims:number;precision:number|null;recall:number|null;correct_action_rate:number|null;identified_cents:number;evaluated_lines:number;false_appeals:number;false_appeal_rate:number|null;expected_recovery_cents:number;recovered_cents:number;investigated_cases:number};
const pct=(value:number|null|undefined)=>value===null||value===undefined?"—":(value*100).toFixed(1)+"%";

type Held={case_id:string;payer:string;reason:string|null;cpt:string|null;why:string;deadline:string|null;cents:number};
type Insights={recovered_series:{at:string;cents:number}[];decisions:number;wins:number;automatic:number;
  expiring:{cents:number;cases:number};week:{cents:number;previous_cents:number};held:Held[];
  recent:{case_id:string;payer:string;outcome:string;recovered_cents:number;at:string;automatic:boolean}[];
  by_payer:{payer:string;cents:number;cases:number}[];by_reason:{rule:string;cases:number}[]};

function dueLabel(deadline:string|null){
  if(!deadline) return {text:"—",soon:false};
  const days=Math.ceil((new Date(deadline+"T00:00:00").getTime()-Date.now())/864e5);
  return {text:days<0?"Past due":days===0?"Today":days===1?"Tomorrow":"in "+days+" days",soon:days<=7};
}

function Home(){
  const overview=useTotals();
  const insights=useQuery({queryKey:["insights"],queryFn:()=>api<Insights>("workspace/insights")});
  const hero=useRef<HTMLDivElement>(null);
  useEntrance(hero,overview.data?"ready":"loading",select=>{
    gsap.from(select(".bar span"),{scaleX:0,transformOrigin:"left center",duration:.9,ease:"power3.out",stagger:.08,delay:.25});
    gsap.from(select(".bar-legend li"),{y:8,autoAlpha:0,duration:.4,stagger:.05,delay:.5});
  });
  const table=useRef<HTMLDivElement>(null);
  useEntrance(table,insights.data?.held.map(i=>i.case_id).join()??"",select=>{gsap.from(select("tbody tr"),{y:10,autoAlpha:0,duration:.35,ease:"power2.out",stagger:.035});});
  if(overview.error) return <ErrorText error={overview.error}/>;
  if(!overview.data) return <p role="status">Loading totals…</p>;
  const data=overview.data, staged=data.stage_cents, more=insights.data;
  const held={cases:sumOf(data.stages,["rejected","blocked"]),cents:sumOf(staged,["rejected","blocked"])};
  const bar=[["Recovered",data.recovered_cents,"#2fa24a","closed"],["Held back",held.cents,"#5468d4","closed"],
    ["Agents working",sumOf(staged,[...groups.progress.stages,...groups.waiting.stages]),"#93a5f3","progress"],
    ["Not recovered",sumOf(staged,["closed","no_action"]),"#b9c0d8","closed"]] as const;
  const denied=bar.reduce((total,[,cents])=>total+cents,0);
  const change=more&&more.week.previous_cents?Math.round((more.week.cents-more.week.previous_cents)/more.week.previous_cents*100):null;
  return <div className="fill">
    <div ref={hero}>
      <Panel className="hero">
        <div className="hero-money">
          <strong><CountUp value={data.recovered_cents} format={dollars}/></strong>
          <p>recovered of {dollars(denied)} denied</p>
        </div>
        <div className="hero-split">
          <div className="bar" role="img" aria-label={"Denied dollars: "+bar.map(([label,cents])=>label+" "+money(cents)).join(", ")}>
            {bar.filter(([,cents])=>cents>0).map(([label,cents,color])=><span key={label} style={{flexGrow:cents,background:color}}/>)}</div>
          <ul className="bar-legend">{bar.map(([label,cents,color,tab])=><li key={label}>
            <Link href={"/claims/"+tab}><span><i style={{background:color}}/>{label}</span><strong>{dollars(cents)}</strong></Link></li>)}</ul>
        </div>
      </Panel>
    </div>
    {insights.error&&<ErrorText error={insights.error}/>}
    {more&&<>
      <div className="tiles">
        <Rise className="tile stat"><span>Recovery rate</span><div><strong><CountUp value={denied?Math.round(data.recovered_cents/denied*100):0} format={v=>denied?v+"%":"—"}/></strong><small>of denied dollars won back</small></div></Rise>
        <Rise className="tile stat"><span>Win rate</span><div><strong><CountUp value={more.decisions?Math.round(more.wins/more.decisions*100):0} format={v=>more.decisions?v+"%":"—"}/></strong><small>{more.decisions?count(more.wins)+" of "+count(more.decisions)+" submissions paid":"No submissions yet"}</small></div></Rise>
        <Rise className="tile stat"><span>Expiring in 7 days</span><div><strong className={more.expiring.cents?"warn":""}><CountUp value={more.expiring.cents} format={dollars}/></strong><small>{count(more.expiring.cases)+" cases"}</small></div></Rise>
        <Rise className="tile stat"><span>Recovered this week</span><div><strong><CountUp value={more.week.cents} format={dollars}/></strong><small className={change!==null&&change>0?"gain":""}>{change!==null?(change>0?"+":"")+change+"% vs last week":"No prior week to compare"}</small></div></Rise>
      </div>
      <Panel className="needs" title={<>{count(held.cases)} case{held.cases===1?"":"s"} held back by the checks · {dollars(held.cents)}</>}
        action={<Link className="more" href="/claims/closed">See closed</Link>}>
        <div className="table-scroll" ref={table}><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Why it was held</th><th scope="col">Deadline</th><th scope="col" className="numeric">At stake</th><th scope="col"><span className="sr">Action</span></th></tr></thead>
        <tbody>{more.held.map(item=>{const due=dueLabel(item.deadline);return <tr key={item.case_id}>
          <td><strong>{item.reason?rulesFor(item.reason):item.case_id}{item.cpt?" · "+item.cpt:""}</strong></td>
          <td>{payers[item.payer]??item.payer}</td><td>{item.why}</td>
          <td className={due.soon?"due":""}>{due.text}</td>
          <td className="numeric"><strong>{dollars(item.cents)}</strong></td>
          <td className="numeric"><Link className="button solid review" href={"/cases/"+item.case_id+"/verification"}>View</Link></td></tr>;})}</tbody></table>
        {!more.held.length&&<p className="message">Every proposal so far has passed verification.</p>}</div>
      </Panel>
    </>}
  </div>;
}

// A grid of dots where the first share are filled: shows a proportion without a chart.
function Units({share,tone=""}:{share:number;tone?:string}){
  const filled=Math.round(Math.max(0,Math.min(1,share))*120);
  return <div className="units" aria-hidden="true">{Array.from({length:120},(_,i)=><i key={i} className={i<filled?tone||"on":""}/>)}</div>;
}
function Performance(){
  const board=useQuery({queryKey:["scoreboard"],queryFn:()=>api<Board>("workspace/scoreboard")});
  const insights=useQuery({queryKey:["insights"],queryFn:()=>api<Insights>("workspace/insights")});
  const overview=useTotals();
  const dots=useRef<HTMLDivElement>(null);
  useEntrance(dots,board.data?"ready":"loading",select=>{
    gsap.from(select(".units i"),{scale:0,autoAlpha:0,duration:.3,ease:"power1.out",stagger:{each:.006}});
  });
  const meters=useRef<HTMLDivElement>(null);
  useEntrance(meters,board.data&&insights.data?"ready":"loading",select=>{
    gsap.from(select(".auto-bar i"),{scaleX:0,transformOrigin:"left center",duration:1.1,ease:"power3.out",delay:.3});
    gsap.from(select(".why u"),{scaleX:0,transformOrigin:"left center",duration:.7,ease:"power3.out",stagger:.08,delay:.6});
    gsap.from(select(".steps i"),{scaleX:0,transformOrigin:"left center",duration:.8,ease:"power3.out",stagger:.12,delay:.5});
  });
  if(board.error||insights.error) return <ErrorText error={(board.error??insights.error)!}/>;
  if(!board.data||!insights.data) return <p role="status">Loading performance…</p>;
  const b=board.data, more=insights.data;
  const right=Math.round((b.correct_action_rate??0)*b.evaluated_lines), cleared=b.flagged_claims-b.detected_claims;
  const stopped=[{label:"Failed verification",cases:overview.data?.stages.rejected??0},{label:"Could not be verified",cases:overview.data?.stages.blocked??0}].filter(r=>r.cases);
  const routed=more.automatic+stopped.reduce((n,r)=>n+r.cases,0), share=routed?more.automatic/routed:0;
  const steps=[["Owed to the lab",b.expected_recovery_cents,""],["Found by the agents",b.identified_cents,""],["Paid by the payer",b.recovered_cents,"green"]] as const;
  return <div className="fill">
    <div className="tiles three" ref={dots}>
      <Panel className="answer"><span>Does it catch the problems?</span><p className="say">Caught <b>{count(b.detected_claims)} of {count(b.planted_claims)}</b> real payment problems.</p><Units share={b.recall??0}/></Panel>
      <Panel className="answer"><span>Does it cry wolf?</span><p className="say"><b>{count(b.detected_claims)} of {count(b.flagged_claims)}</b> flags were real. The agents cleared the other {count(cleared)} themselves.</p><Units share={b.precision??0}/></Panel>
      <Panel className="answer"><span>Does it make the right call?</span><p className="say"><b className="good">{count(right)} of {count(b.evaluated_lines)}</b> claim lines got the right action, and <b className="good">{count(b.false_appeals)}</b> appeals were filed on correct denials.</p><Units share={b.correct_action_rate??0} tone="good"/></Panel>
    </div>
    <div className="dash even stretch" ref={meters}>
      <Panel className="answer"><span>How much gets sent?</span>
        <h2>{routed?pct(share).replace(".0","")+" of proposals were sent automatically":"No proposals have been checked yet"}</h2>
        <div className="auto-bar" role="img" aria-label={"Sent automatically "+pct(share)}><i style={{width:share*100+"%"}}/></div>
        <span>What the checks held back</span>
        <div className="why">{stopped.map(r=><div key={r.label}>{r.label}<i><u style={{width:r.cases/Math.max(1,...stopped.map(x=>x.cases))*100+"%"}}/></i><b>{count(r.cases)}</b></div>)}
          {!stopped.length&&<p>Nothing has been held back.</p>}</div></Panel>
      <Panel className="answer"><span>Does the money add up?</span><h2>From owed to paid</h2>
        <div className="steps">{steps.map(([label,cents,tone])=><div key={label} className={tone}>{label}<b>{dollars(cents)}</b><i style={{width:cents/Math.max(1,b.expected_recovery_cents)*100+"%"}}/></div>)}</div>
        <p className="muted">Paid only counts cases that passed every check and were submitted.</p></Panel>
    </div>
  </div>;
}

function Queue({group}:{group:Group}){
  const [payer,setPayer]=useState("");
  const [sort,setSort]=useState("latest");
  const [advanced,setAdvanced]=useState<Record<string,string>>({});
  const [more,setMore]=useState(false);
  const [page,setPage]=useState(1);
  const [pageInput,setPageInput]=useState("1");
  const goToPage=(value:number)=>{setPage(value);setPageInput(String(value));};
  const stages=groups[group].stages, mixed=stages.length>1;
  const applied=Object.keys(advanced).length+(payer?1:0);
  const params=new URLSearchParams({sort,limit:"8",stage:stages.join(","),...(payer?{payer}:{}),page:String(page),...advanced});
  const result=useQuery({queryKey:["cases",params.toString()],staleTime:0,refetchInterval:sort==="latest"?1000:false,queryFn:()=>api<{items:Case[];next_cursor:string|null;page:number;total:number;total_pages:number}>("cases?"+params)});
  const resolvedPage=result.data?.page;
  useEffect(()=>{
    if(resolvedPage!==undefined){setPage(resolvedPage);setPageInput(String(resolvedPage));}
  },[resolvedPage]);
  const table=useRef<HTMLDivElement>(null);
  useEntrance(table,result.data?group+sort+page:"",select=>{gsap.from(select("tbody tr"),{y:10,autoAlpha:0,duration:.35,ease:"power2.out",stagger:.035});});
  return <Panel title={groups[group].label} action={<div className="actions">
        <label className="inline">Sort by<select aria-label="Sort by" value={sort} onChange={e=>{setSort(e.target.value);goToPage(1);}}><option value="latest">Latest</option><option value="risk">Dollars at risk</option></select></label>
        <button className="primary" aria-expanded={more} onClick={()=>setMore(!more)}><Filter size={16} fill="currentColor"/>Filters{applied ? ` (${applied})` : ""}</button></div>}>
      {more&&
        <form className="filters" onSubmit={e=>{
          e.preventDefault();const data=new FormData(e.currentTarget);
          const values=Object.fromEntries([...data].filter(([,value])=>String(value).trim()).map(([key,value])=>[key,String(value).trim()]));
          for(const field of ["min_cents","max_cents"]) if(values[field]) values[field]=String(Math.round(Number(values[field])*100));
          setAdvanced(values);goToPage(1);
        }}>
          <label>Payer<select aria-label="Payer" value={payer} onChange={e=>{setPayer(e.target.value);goToPage(1);}}><option value="">All payers</option>{Object.entries(payers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
          <label>Screen reason<select name="reason"><option value="">All reasons</option>{Object.entries(rules).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label>CPT<input name="cpt" maxLength={5} /></label>
          <label>CARC<input name="carc" maxLength={4} /></label>
          <label>Minimum at risk ($)<input name="min_cents" type="number" min="0" step=".01"/></label>
          <label>Maximum at risk ($)<input name="max_cents" type="number" min="0" step=".01"/></label>
          <label>Due by<input name="due_by" type="date"/></label>
          <button className="primary">Apply filters</button>
          <button type="reset" onClick={()=>{setAdvanced({});setPayer("");goToPage(1);}}>Clear</button>
        </form>}
      {result.error?<ErrorText error={result.error}/>:!result.data?<p className="message" role="status">Loading cases…</p>:
      <><div className="table-scroll" ref={table}><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Flag</th>{mixed&&<th scope="col">Status</th>}<th scope="col">Filing deadline</th><th scope="col" className="numeric">At risk</th></tr></thead>
      <tbody>{result.data.items.map(item=><tr key={item.case_id}><td><Link className="case-link" href={"/cases/"+item.case_id}>{item.case_id}</Link></td><td>{payers[item.payer]??item.payer}</td><td className="clip">{item.reasons.map(rulesFor).join(" · ")}</td>
        {mixed&&<td><span className={"badge "+(stageTone[item.stage]??"neutral")}>{item.stage_label}</span></td>}<td>{item.deadline}</td><td className="numeric"><strong>{dollars(item.risk_cents)}</strong></td></tr>)}</tbody></table></div>
      {!result.data.items.length&&<p className="message">No cases here{applied?" match these filters":""}.</p>}
      <div className="pager">
        <button disabled={result.data.page<=1||result.isFetching} onClick={()=>goToPage(result.data!.page-1)}><ArrowLeft size={14}/> Previous</button>
        <form onSubmit={e=>{
          e.preventDefault();const requested=Number(pageInput);
          if(Number.isInteger(requested)&&requested>=1&&requested<=result.data!.total_pages) goToPage(requested);
        }}>
          <label htmlFor="claims-page">Page</label>
          <input id="claims-page" aria-label="Page number" type="number" min={1} max={Math.max(1,result.data.total_pages)} step={1} required
            value={result.data.total_pages?pageInput:"0"} disabled={!result.data.total_pages}
            onChange={e=>setPageInput(e.target.value)}/>
          <span>of {result.data.total_pages} · {count(result.data.total)} cases</span>
          <button type="submit" disabled={!result.data.total_pages||result.isFetching}>Go</button>
        </form>
        <button disabled={!result.data.total_pages||result.data.page>=result.data.total_pages||result.isFetching}
          onClick={()=>goToPage(result.data!.page+1)}>Next <ArrowRight size={14}/></button>
      </div></>}
    </Panel>;
}
function rulesFor(rule:string){return rules[rule]??rule;}

function CaseView({id,tab}:{id:string;tab?:string}){
  const record=useQuery({queryKey:["case",id],queryFn:()=>api<Detail>("cases/"+id)});
  const claim=useQuery({queryKey:["claim",record.data?.claim_id],queryFn:()=>api<Claim>("claims/"+record.data?.claim_id),enabled:!!record.data});
  if(record.error||claim.error) return <ErrorText error={(record.error??claim.error)!}/>;
  if(!record.data||!claim.data) return <p role="status">Loading case…</p>;
  const item=record.data, data=claim.data;
  return <>
    <CaseStatus item={item} id={id} context={item.claim_id+" · "+(payers[data.payer]??data.payer)}/>
    {tab==="documents"?<DocumentsTab claim={data}/>:tab==="verification"?<VerificationTab caseId={id}/>:tab==="submission"?<SubmissionTab caseId={id} claim={data}/>:tab==="history"?<HistoryTab id={id}/>:
    <div className="case-layout">
      <Panel title="Claim lines" action={<span>Service {data.dos}</span>}><div className="table-scroll"><table><thead><tr><th scope="col">CPT</th><th scope="col">Adjustment</th><th scope="col" className="numeric">Expected</th><th scope="col" className="numeric">Paid</th><th scope="col" className="numeric">Shortfall</th></tr></thead>
      <tbody>{data.lines.map(line=>{const expected=Math.max(0,line.rate*line.units-line.patient);return <tr key={line.id}><td><strong>{line.cpt}</strong><small>{line.id}</small></td><td>{line.carc?"CARC "+line.carc:"—"}</td><td className="numeric">{money(expected)}</td><td className="numeric">{line.paid===null?"Pending":money(line.paid)}</td><td className="numeric"><strong>{money(Math.max(0,expected-(line.paid??0)))}</strong></td></tr>;})}</tbody></table></div>
      <div className="inner"><h2>Why it was flagged</h2>{item.reasons.map(f=><div className="finding" key={f.rule+f.line_id}><span className="badge neutral">{f.rule}</span><strong>{rulesFor(f.rule)}</strong><small>{f.line_id}</small></div>)}</div></Panel>
      <Rise className="tile"><span>{item.recovered_cents?"Recovered":"Amount at risk"}</span><strong className="big-money"><CountUp value={item.recovered_cents||item.risk_cents} format={money}/></strong>
        <p>Filing deadline <strong>{data.deadline}</strong></p>
        <Link className="button primary" href={"/cases/"+id+"/documents"}>See documents <ArrowRight size={16}/></Link></Rise>
    </div>}
  </>;
}

const sheet={display:"block",width:"100%",height:"75vh",minHeight:480,border:"1px solid #d5daee",borderRadius:12,background:"#fff"} as const;
const useClaimForm=(id:string)=>useQuery({queryKey:["claim-form",id],queryFn:()=>api<ClaimFormData>("claims/"+id+"/form")});
// The two documents that start a dispute: what the lab billed and what the insurer answered.
function DocumentsTab({claim}:{claim:Claim}){
  const [shown,setShown]=useState<"claim"|"reply">("claim");
  const form=useClaimForm(claim.id);
  return <div className="split">
    <Panel title="Documents"><div className="inner">
      {([["claim","Claim form","Lab → insurer"],["reply","Insurer payment","Insurer → lab"]] as const).map(([key,name,direction])=>
        <button className="doc" aria-pressed={shown===key} onClick={()=>setShown(key)} key={key}><FileText size={17}/><span>{name}<small>{direction}</small></span></button>)}</div></Panel>
    <Panel><div className="inner">{shown==="claim"?<ClaimFormViewer claimId={claim.id}/>:
      form.error?<ErrorText error={form.error}/>:!form.data?<p role="status">Loading insurer payment…</p>:
      <iframe title="Insurer payment" sandbox="" srcDoc={renderRemittance(form.data,claim.lines,claim.payer)} style={sheet}/>}</div></Panel>
  </div>;
}
const kindNames:Record<string,string> = {claim_form:"Claim form",remittance:"Remittance advice",authorization:"Authorization letter",requisition:"Lab requisition",contract:"Payer contract",result:"Lab result report",submission_receipt:"Submission receipt",coverage:"Eligibility record",policy:"Payer policy",clinical_record:"Clinical record"};

function CaseStatus({item,id,context}:{item:Detail;id:string;context:string}){
  const client=useQueryClient();
  const retry=useMutation({mutationFn:()=>api("workspace/cases/"+id+"/retry",{}),onSuccess:()=>{void client.invalidateQueries();}});
  const meaning:Record<string,string> = {
    queued:"Waiting for the Resolution agent.",investigating:"Agents are investigating or the independent check is running.",
    
    closed:"Closed with nothing recovered.",rejected:"The proposal did not pass independent verification, so nothing was sent.",
    blocked:"Investigation finished but could not be verified.",waiting:"Waiting on records before anything can be proposed.",
    no_action:"Nothing recoverable was found."};
  return <div className={"status-banner "+(stageTone[item.stage]??"neutral")} role="status">
    <div><strong>{item.stage_label}</strong>{meaning[item.stage]&&<span>{meaning[item.stage]}</span>}{item.note&&<small>{item.note}</small>}</div>
    <small>{context}</small>
    {item.retryable&&<button disabled={retry.isPending} onClick={()=>retry.mutate()}>Retry investigation</button>}
    {retry.error&&<ErrorText error={retry.error as Error}/>}</div>;
}

type Check={check_id:string;name:string;ok:boolean;severity:string};
type Verified={integrity_ok:boolean;routing?:{automatic:boolean;reason:string};reviews:{proposal:{proposal_id:string;action:string;expected_recovery_usd:string};critique?:{concerns:{concern_id:string;claim:string;severity:string}[]};
  verification:{verdict:string;checks:Check[];model_review?:{supported:boolean;reason:string;model:string}|null}}[]};
const verdictTone:Record<string,string>={verified:"green",needs_review:"amber",rejected:"red"};
function VerificationTab({caseId}:{caseId:string}){
  const verification=useQuery({queryKey:["verification",caseId],queryFn:()=>api<Verified>("cases/"+caseId+"/verification")});
  if(verification.error) return <Panel><p className="message">{verification.error.message==="No verification yet"?"This case has not been independently verified yet.":verification.error.message}</p></Panel>;
  if(!verification.data) return <p role="status">Loading independent verification…</p>;
  return <div className={"dash "+(verification.data.reviews.length>1?"even":"single")}>
    {!verification.data.integrity_ok&&<p className="error">Verification integrity mismatch</p>}
    {verification.data.routing&&<div className={"status-banner wide "+(verification.data.routing.automatic?"green":"amber")}><div><strong>{verification.data.routing.automatic?"Submitted automatically":"Not submitted"}</strong><span>{verification.data.routing.reason}</span></div></div>}
    {verification.data.reviews.map(r=>{
      const review=r.verification.model_review, passed=r.verification.checks.filter(c=>c.ok);
      // The model's own explanation replaces its bare failed check.
      const failed=r.verification.checks.filter(c=>!c.ok&&!(review&&c.check_id==="V-02-MODEL"));
      return <Panel key={r.proposal.proposal_id} title={cap(r.proposal.action.replaceAll("_"," "))+" · "+money(Number(r.proposal.expected_recovery_usd)*100)}
          action={<span className={"badge "+(verdictTone[r.verification.verdict]??"neutral")}>{r.verification.verdict.replaceAll("_"," ")}</span>}><div className="inner">
        {failed.length>0&&<ul className="checks">{failed.map(c=><li key={c.check_id}><span className="badge amber"><X size={13}/>&nbsp;Needs attention</span>{c.name}</li>)}</ul>}
        {review&&<div className="note"><strong>Model review: {review.supported?"reasoning supported":"reasoning not supported"}</strong><p>{review.reason}</p></div>}
        {r.critique?.concerns.map(c=><div className="note" key={c.concern_id}><strong>Critic concern ({c.severity})</strong><p>{c.claim}</p></div>)}
        <details><summary><span className="badge green"><Check size={13}/>&nbsp;{passed.length} checks passed</span></summary>
          <ul className="checks">{passed.map(c=><li key={c.check_id}>{c.name}</li>)}</ul></details>
      </div></Panel>;})}
  </div>;
}

function SubmissionTab({caseId,claim}:{caseId:string;claim:Claim}){
  const result=useQuery({queryKey:["case-review",caseId],queryFn:()=>api<{proposals:{id:string;payload:{investigation:{findings?:Argument[]};plan:{proposals?:Sent[]}}}[];payer_decision:{payload:{outcome:string;recovered_cents:number}}|null}>("workspace/cases/"+caseId+"/review"),refetchInterval:3000});
  const form=useClaimForm(claim.id);
  const docs=useQuery({queryKey:["documents",claim.id],queryFn:()=>api<{documents:Evidence[]}>("claims/"+claim.id+"/documents")});
  const error=result.error??form.error??docs.error;
  if(error) return <ErrorText error={error}/>;
  if(!result.data||!form.data||!docs.data) return <p role="status">Loading submission…</p>;
  const decision=result.data.payer_decision;
  // A payer decision exists only for what was actually sent.
  if(!decision) return <Panel><p className="message">Nothing has been sent for this case. A proposal is submitted automatically once it passes independent verification.</p></Panel>;
  const enclosures=(findings:Argument[])=>[...new Set(findings.flatMap(f=>f.evidence_refs.map(ref=>docs.data.documents.find(d=>d.doc_id===ref.split("#")[0])?.kind)).filter(kind=>kind!==undefined))].map(kind=>kindNames[kind]??kind);
  const recovered=decision.payload.recovered_cents;
  const first=claim.lines.reduce((sum,line)=>sum+(line.paid??0),0);
  return <div className="dash single">
    <div className={"status-banner "+(recovered?"green":"neutral")} role="status"><div><strong>{recovered?"The insurer paid up":"The insurer upheld its decision"}</strong>
      <span>First paid {money(first)} · after the dispute {money(recovered)} more · total received {money(first+recovered)}</span></div></div>
    {result.data.proposals.flatMap(p=>(p.payload.plan.proposals??[]).map((sent,i)=>{
      const findings=(p.payload.investigation.findings??[]).filter(f=>sent.claim_line_ids.includes(f.claim_line_id));
      const title=disputeTitles[sent.action];
      return <Panel key={p.id+i} title={(title??cap(sent.action.replaceAll("_"," ")))+" · "+money(Number(sent.expected_recovery_usd)*100)} action={title&&<span className="badge green">Sent automatically</span>}><div className="inner">
        {title?<><iframe title={title} sandbox="" srcDoc={renderDispute(sent,form.data,claim.lines,findings,enclosures(findings))}
            style={{display:"block",width:"100%",height:"75vh",minHeight:480,border:"1px solid #d5daee",borderRadius:12,background:"#fff"}}/></>:
          <p>No dispute letter: {sent.action==="accept_denial"?"the agents agreed the insurer was right.":"this action does not send a letter to the insurer."}</p>}
      </div></Panel>;}))}
  </div>;
}

// Every agent is a plain dot with two eyes; colour and the way it moves while working tell them apart.
const bots:Record<string,string> = {screening:"#00b8c4",resolution:"#4f5bd5",coverage:"#1f7aff",audit:"#ff9a1f",evidence:"#12b76a",critic:"#f0349b",validator:"#7a5cff"};
function Bot({name,working=false,off=false,size=64}:{name:string;working?:boolean;off?:boolean;size?:number}){
  return <span className={"bot "+name+(working?" working":"")+(off?" off":"")} style={{"--c":bots[name],fontSize:size} as CSSProperties} aria-hidden="true">
    <span className="bot-body"><span className="bot-eyes"><i/><i/></span>{name==="screening"&&<span className="bot-scan"/>}</span>
    {name==="resolution"&&<span className="bot-orbit"><b/><b/><b/></span>}{name==="validator"&&<span className="bot-ring"/>}</span>;
}

type Routing={task_id:string|null;attempts:number;status:string;state:string|null;last_error:string|null;
  investigation?:{metadata?:{visited?:unknown};artifacts?:{name:string;parts:{data:{findings?:{agent:string;kind:string;rationale:string;amount_usd:string}[];proposal?:{action:string}|null}}[]}[]}|null};
type Step="done"|"now"|"todo"|"skip";
// Where each stop sits on the trace, as a percentage of the drawing.
const stops:Record<string,[number,number,string]> = {intake:[5,50,"Intake"],screening:[17,50,"Screening"],resolution:[31,50,"Resolution"],coverage:[47,20,"Coverage"],audit:[47,50,"Audit"],evidence:[47,80,"Evidence"],
  critic:[63,50,"Critic"],validator:[76,50,"Validator"],auto:[92,27,"Submitted automatically"],held:[92,73,"Held back"]};
const tracks=[["intake","screening"],["screening","resolution"],["resolution","coverage"],["resolution","audit"],["resolution","evidence"],["coverage","critic"],["audit","critic"],["evidence","critic"],
  ["critic","validator"],["validator","auto"],["validator","held"]];

function HistoryTab({id}:{id:string}){
  const record=useQuery({queryKey:["case",id],queryFn:()=>api<Detail>("cases/"+id)});
  const route=useQuery({queryKey:["routing",id],queryFn:()=>api<Routing>("workspace/routing/"+id),refetchInterval:2000});
  const verification=useQuery({queryKey:["verification",id],queryFn:()=>api<Verified>("cases/"+id+"/verification")});
  const audit=useQuery({queryKey:["audit",id],queryFn:()=>api<{integrity_ok:boolean;events:number;head_hash?:string}>("cases/"+id+"/audit")});
  if(route.error||audit.error||record.error) return <ErrorText error={(route.error??audit.error??record.error)!}/>;
  if(!route.data||!record.data) return <p role="status">Loading the case trace…</p>;
  const item=record.data, chain=audit.data, checked=verification.data;
  const result=route.data.investigation?.artifacts?.find(a=>a.name==="claim-investigation-result")?.parts[0]?.data;
  const findings=result?.findings??[];
  const visited=new Set([...findings.map(f=>f.agent),...(Array.isArray(route.data.investigation?.metadata?.visited)?route.data.investigation!.metadata!.visited as string[]:[])]);
  const finished=route.data.state==="TASK_STATE_COMPLETED", automatic=checked?.routing?.automatic===true;
  const review:Step=checked?"done":finished&&item.stage==="investigating"?"now":finished?"skip":"todo";
  const step:Record<string,Step>={intake:"done",screening:"done",resolution:finished?"done":route.data.task_id?"now":"todo",critic:review,validator:review,
    auto:automatic?"done":"todo",held:checked&&!automatic?"done":"todo"};
  for(const name of ["coverage","audit","evidence"]) step[name]=finished?(visited.has(name)?"done":"skip"):"todo";
  const outcome=item.recovered_cents?"+"+dollars(item.recovered_cents)+" recovered":item.stage==="closed"?"denial upheld":"";
  const note:Record<string,string>={intake:"",screening:item.reasons.length+" rules flagged",
    resolution:finished?(result?.proposal?.action.replaceAll("_"," ")??"no action proposed"):route.data.task_id?"investigating":"queued",
    critic:checked?checked.reviews.reduce((n,r)=>n+(r.critique?.concerns.length??0),0)+" concerns":review==="skip"?"nothing to review":"",
    validator:checked?[...new Set(checked.reviews.map(r=>r.verification.verdict.replaceAll("_"," ")))].join(", "):"",
    auto:automatic?(outcome||"sent to the payer"):"",held:step.held==="todo"?"":"not sent"};
  for(const name of ["coverage","audit","evidence"]){const n=findings.filter(f=>f.agent===name).length;note[name]=step[name]==="skip"?"not needed":step[name]==="done"?(n?n+(n===1?" finding":" findings"):"consulted"):"";}
  const lit=(a:string,b:string)=>step[a]==="done"&&(step[b]==="done"||step[b]==="now");
  return <>
    <Panel title="Case trace" action={<span>{item.stage_label} · {money(item.recovered_cents||item.risk_cents)}</span>}><div className="trace">
      <svg viewBox="0 0 1000 400" preserveAspectRatio="none" aria-hidden="true">{tracks.map(([a,b])=><path key={a+b} d={`M${stops[a][0]*10},${stops[a][1]*4} L${stops[b][0]*10},${stops[b][1]*4}`} className={lit(a,b)?"lit":""} vectorEffect="non-scaling-stroke"/>)}</svg>
      <ol>{Object.entries(stops).map(([name,[x,y,label]])=><li key={name} className={"stop "+step[name]} style={{left:x+"%",top:y+"%"}} aria-current={step[name]==="now"?"step":undefined}>
        {name in bots?<Bot name={name} size={42} off={step[name]==="todo"||step[name]==="skip"} working={step[name]==="now"}/>:<span className="stop-mark"/>}
        <strong>{label}</strong><small>{note[name]}</small></li>)}</ol>
    </div></Panel>
    <div className="dash">
      <Panel title="What the agents found"><div className="rows found">
        {findings.slice(0,2).map((f,i)=><a key={i}><Bot name={f.agent in bots?f.agent:"resolution"} size={26}/><span>{f.rationale}<small>{cap(f.agent)} · {f.kind.replaceAll("_"," ")}</small></span><strong>{money(Number(f.amount_usd)*100)}</strong></a>)}
        {!findings.length&&<p>{item.note??"No findings have been recorded for this case yet."}</p>}
        {checked?.routing&&<p className="muted">{checked.routing.reason}</p>}</div></Panel>
      <Panel title="Audit chain" action={chain&&<span className={"badge "+(chain.integrity_ok?"green":"red")}>{chain.integrity_ok?"Integrity intact":"Integrity mismatch"}</span>}><div className="rows">
        <a><span>Recorded events</span><strong>{chain?count(chain.events):"—"}</strong></a>
        <p className="muted">Each event is hashed with the one before it, so any edit to the record is detectable.</p></div></Panel>
    </div>
  </>;
}

type AgentInfo={name:string;port:number;role:string;summary:string;online:boolean;skills:string[];queued:number;running:number;parked:number;completed:number;failed:number;per_minute:number;recent:{task_id:string;state:string;case_id:string|null;skill:string|null}[];in_backend:boolean;reviews:number|null};
// Canvas positions on a 1000 by 800 drawing, and the links cases travel along.
const seats:Record<string,[number,number]> = {screening:[100,400],resolution:[340,400],coverage:[570,150],audit:[610,400],evidence:[570,660],critic:[870,260],validator:[870,560]};
const links=[["screening","resolution",0],["resolution","coverage",-30],["resolution","audit",0],["resolution","evidence",30],["audit","critic",-20],["critic","validator",40]] as const;
const listTabs={all:"All",held:"Held back",closed:"Done"} as const;
function Agents(){
  const result=useQuery({queryKey:["agents"],refetchInterval:2000,queryFn:()=>api<{agents:AgentInfo[]}>("workspace/agents")});
  const totals=useTotals();
  const feed=useQuery({queryKey:["activity"],refetchInterval:3000,queryFn:()=>api<{items:{case_id:string;payer:string;risk_cents:number;stage:string;stage_label:string}[]}>("workspace/activity?limit=40")});
  const [show,setShow]=useState<keyof typeof listTabs>("all");
  // Most tasks finish between two refreshes, so an agent whose total just rose still counts as working.
  const seen=useRef<Record<string,{done:number;at:number}>>({});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p role="status">Loading agents…</p>;
  const by=Object.fromEntries(result.data.agents.map(a=>[a.name,a]));
  const stages=totals.data?.stages;
  const active=(name:string)=>name==="screening"?(stages?.queued??0):(by[name]?.running??0)+(by[name]?.queued??0);
  const done=(name:string)=>name==="screening"?(totals.data?.cases??0):(by[name]?.completed??0);
  const working=(name:string)=>{
    const total=done(name), last=seen.current[name];
    if(!last) seen.current[name]={done:total,at:0};
    else if(total!==last.done) seen.current[name]={done:total,at:total>last.done?Date.now():0};
    return (name!=="screening"&&active(name)>0)||Date.now()-seen.current[name].at<7000;
  };
  const doing=(name:string)=>name==="screening"?"Screening new claims":(by[name]?.recent.find(t=>t.state==="running")?.skill??by[name]?.skills[0]??"working").replaceAll("_"," ");
  const curve=(a:string,b:string,bend:number)=>{const [x1,y1]=seats[a],[x2,y2]=seats[b];return `M${x1},${y1} Q${(x1+x2)/2},${(y1+y2)/2+bend} ${x2},${y2}`;};
  const rows=(feed.data?.items??[]).filter(i=>show==="all"||(show==="held"?["rejected","blocked"].includes(i.stage):groups.closed.stages.includes(i.stage as never))).slice(0,8);
  const stats=[["In flight",sumOf(stages,groups.progress.stages),""],["Held back",sumOf(stages,["rejected"]),"hot"],["Waiting",sumOf(stages,groups.waiting.stages),""],["Done",sumOf(stages,["paid","closed","no_action"]),""]] as const;
  return <div className="agents">
    <Panel><div className="floor"><div className="floor-box">
      <svg viewBox="0 0 1000 800" aria-hidden="true">{links.map(([a,b,bend])=><g key={a+b}><path d={curve(a,b,bend)}/>
        {working(b)&&<circle r="6" fill={bots[b]}><animateMotion dur="1.6s" repeatCount="indefinite" path={curve(a,b,bend)}/></circle>}</g>)}</svg>
      {Object.entries(seats).map(([name,[x,y]])=>{const busy=working(name), pending=active(name);
        return <div key={name} className={"seat"+(busy?" busy":"")} style={{left:x/10+"%",top:y/8+"%","--c":bots[name]} as CSSProperties}>
          {busy&&<span className="doing"><span>{cap(doing(name))}</span>{name!=="screening"&&pending>1&&<b>+{pending-1}</b>}</span>}
          <Bot name={name} working={busy} off={name!=="screening"&&by[name]?.online===false}/>
          <strong>{cap(name)}</strong><small>{count(pending)} {name==="screening"?"queued":"active"} · {count(done(name))} done</small></div>;})}
    </div></div></Panel>
    <Panel><div className="case-side">
      <div className="side-stats">{stats.map(([label,value,tone])=><div key={label} className={tone}><b>{count(value)}</b>{label}</div>)}</div>
      <div className="segmented small" role="radiogroup" aria-label="Show cases">{Object.entries(listTabs).map(([key,label])=>
        <button key={key} role="radio" aria-checked={show===key} onClick={()=>setShow(key as keyof typeof listTabs)}>{label}</button>)}</div>
      <div className="rows cases-live">{rows.map(i=><Link key={i.case_id} href={"/cases/"+i.case_id+"/history"}><span>{i.case_id}<small>{payers[i.payer]??i.payer}</small></span>
        <span className="right"><strong>{dollars(i.risk_cents)}</strong><span className={"badge "+(stageTone[i.stage]??"neutral")}>{i.stage_label}</span></span></Link>)}
        {feed.data&&!rows.length&&<p>No cases here yet.</p>}{feed.error&&<ErrorText error={feed.error}/>}</div>
    </div></Panel>
  </div>;
}
type Lesson={id:string;agent:string;payer_id:string;cpt:string;check_name:string;lesson:string;instruction:string;model:string|null;seen:number;recalled:number;case_id:string|null};
function Learning(){
  const result=useQuery({queryKey:["learning"],refetchInterval:3000,queryFn:()=>api<{lessons:Lesson[];agents:{agent:string;version:string;rules:string[]}[]}>("workspace/learning")});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p role="status">Loading lessons…</p>;
  const {lessons,agents}=result.data;
  const total=(key:"seen"|"recalled")=>lessons.reduce((sum,l)=>sum+l[key],0);
  return <>
    <div className="tiles three">
      {([["Lessons learned",lessons.length],["Held-back proposals studied",total("seen")],["Times recalled on later cases",total("recalled")]] as const).map(([name,value])=>
        <Rise className="tile" key={name}><small>{name}</small><p><strong style={{fontSize:"1.8rem"}}>{count(value)}</strong></p></Rise>)}
    </div>
    <Panel title="Lessons" action={<span>Written when a check holds back a proposal</span>}><div className="inner stack">
      {!lessons.length&&<p>No lessons yet. When a check holds back a proposal, the Learning agent writes one here.</p>}
      {lessons.map(l=><div key={l.id} style={{borderBottom:"1px solid #e3e7f5",paddingBottom:14}}>
        <p style={{display:"flex",gap:8,flexWrap:"wrap",margin:"0 0 8px"}}><span className="badge blue">For {cap(l.agent)}</span>
          <span className="badge neutral">{payers[l.payer_id]??l.payer_id}</span><span className="badge neutral">CPT {l.cpt}</span></p>
        <p style={{margin:"0 0 6px"}}>{l.lesson}</p>
        <p className="muted" style={{margin:0}}>Failed check: {l.check_name} · seen {count(l.seen)}× · recalled {count(l.recalled)}×
          {l.model?" · written by Claude":""}{l.case_id&&<> · <Link href={"/cases/"+l.case_id}>See the case</Link></>}</p>
      </div>)}
    </div></Panel>
    {agents.length>0&&<Panel title="Rules added to agent instructions"><div className="inner stack">
      {agents.map(a=><div key={a.agent}><p><strong>{cap(a.agent)}</strong> · instructions version {a.version}</p>
        <ul>{a.rules.map(rule=><li key={rule}>{rule.replaceAll("_"," ")}</li>)}</ul></div>)}
    </div></Panel>}
  </>;
}
type Generation = {seed:number;requested:number;created:number;existing:number;flagged:number;case_id:string|null;status:string};
function Demo(){
  const client=useQueryClient();
  const [amount,setAmount]=useState(100);
  const [seed,setSeed]=useState(42);
  const mutation=useMutation({
    mutationFn:(body:{count:number;seed:number})=>api<Generation>("workspace/generate",body),
    onSuccess:async()=>{await client.invalidateQueries();},
    onError:async()=>{await client.invalidateQueries();},
  });
  const busy=mutation.isPending;
  return <Panel title="Add claims"><form className="inner stack" onSubmit={e=>{e.preventDefault();mutation.mutate({count:amount,seed});}}>
      <p>Save claims and supporting documents to the shared database, then screen them for discrepancies.</p>
      <label>Number of claims<input type="number" min={1} max={500} required value={amount} disabled={busy} onChange={e=>setAmount(Number(e.target.value))}/></label>
      <label>Batch number<input type="number" min={0} max={2147483647} required value={seed} disabled={busy} onChange={e=>setSeed(Number(e.target.value))}/></label>
      <p className="muted">Use a new batch number to bring in new claims. Repeating one will not create duplicates.</p>
      <button className="primary" disabled={busy}>{busy?"Adding and screening…":"Add claims"}</button>
      {mutation.error&&<><ErrorText error={mutation.error}/><p>Some claims may already have been saved. Retry with the same batch number and count to finish without duplicates.</p></>}
      {mutation.data&&<div role="status"><p>{mutation.data.created} new claims saved · {mutation.data.existing} already present · {mutation.data.flagged} flagged cases.</p>
        <p>Screening is complete. Flagged cases are queued for investigation; the agent worker processes them separately.</p>
        <div className="actions"><Link className="button" href="/claims/progress">Open cases</Link>
        {mutation.data.case_id&&<Link className="button primary" href={"/cases/"+mutation.data.case_id}>Open generated case</Link>}</div>
      </div>}
    </form></Panel>;
}
