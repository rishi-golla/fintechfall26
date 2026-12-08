"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, FileText, Filter, Minus, X } from "lucide-react";
import { ClaimFormViewer } from "./claim-forms/ClaimFormViewer";
import { CountUp, Rise, gsap, useEntrance, useGSAP, useRise, useThumb } from "./motion";

type Role = "analyst" | "manager" | "editor";
type Case = {status:string;stage:string;stage_label:string;case_id:string; claim_id:string; payer:string; priority:string; risk_cents:number; deadline:string; reasons:string[]};
type Finding = {rule:string; line_id:string; cents:number; evidence_refs:string[]};
type Detail = Omit<Case,"reasons"> & {reasons:Finding[];note:string|null;retryable:boolean;recovered_cents:number};
type Line = {id:string; cpt:string; units:number; rate:number; patient:number; paid:number|null; carc:string};
type Claim = {id:string;patient_id:string;payer:string; deadline:string; dos:string; lines:Line[]};
type Evidence = {doc_id:string; kind:string; text:string};
type Totals = {claims:number;cases:number;risk_cents:number;urgent:number|null;recovered_cents:number;stages:Record<string,number>;stage_cents?:Record<string,number>};

const payers:Record<string,string> = {"golden-state":"Golden State Health Plan","pacific-shield":"Pacific Shield","medicare-sim":"Medicare (simulated)","calcare-medicaid":"CalCare Medicaid"};
const rules:Record<string,string> = {"R-01":"Denied line","R-02":"Underpayment","R-03":"Partial denial","R-04":"Bundling","R-05":"Authorization on file","R-06":"Supporting diagnosis","R-07":"Repeat test","R-08":"Timely filing","R-09":"Secondary coverage","R-10":"Missing remit","R-11":"Filing deadline"};
const states:Record<string,string> = {needs_analyst:"Needs analyst",needs_manager:"Needs manager",approved:"Approved for submission",closed:"Closed",rejected:"Rejected"};
const stageNames:Record<string,string> = {queued:"Queued",investigating:"Investigating",awaiting_approval:"Awaiting approval",paid:"Paid",closed:"Closed, nothing recovered",rejected:"Rejected",blocked:"Blocked",waiting:"Waiting on records",manual:"Manual review",no_action:"No action needed"};
const stageTone:Record<string,string> = {paid:"green",blocked:"red",rejected:"red",waiting:"amber",manual:"amber",awaiting_approval:"blue",queued:"neutral",investigating:"blue",closed:"neutral",no_action:"neutral"};
const stageOrder=["queued","investigating","awaiting_approval","paid","rejected","blocked","waiting","manual","no_action","closed"];
const money = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(cents/100);
// Summary figures read better in whole dollars; claim lines keep their cents.
const dollars = (cents:number) => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0}).format(cents/100);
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

const sections = [["/platform","Home","home"],["/claims","Cases","cases"],["/agents","Agents","agents"],["/performance","Performance","performance"]] as const;
const subtitles:Record<string,string> = {claims:"Flagged claims, grouped by who acts next",
  performance:"Accuracy measured against the hidden answer key",demo:"Generate synthetic claims for the demo"};
// One solid icon set, drawn here so the sidebar does not depend on outline icons.
const glyphs:Record<string,string> = {
  home:"M3 5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm10 0a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2zM3 17a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm10-4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2z",
  cases:"M4 4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zm9 0v5h5zM8 13h8v1.8H8zm0 4h6v1.8H8z",
  agents:"M12 2a3 3 0 0 1 1 5.8V10h5a2 2 0 0 1 2 2v2.2a3 3 0 1 1-2 0V12h-5v2.2a3 3 0 1 1-2 0V12H6v2.2a3 3 0 1 1-2 0V12a2 2 0 0 1 2-2h5V7.8A3 3 0 0 1 12 2z",
  performance:"M4 13h3.5v8H4zm6.2-6h3.6v14h-3.6zM16.5 3H20v18h-3.5z",
  demo:"M9 2h6v2h-1v5.2l5.4 9A2 2 0 0 1 17.7 21H6.3a2 2 0 0 1-1.7-2.8l5.4-9V4H9z",
};
function Glyph({name}:{name:string}){return <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d={glyphs[name]}/></svg>;}
function Mark(){
  return <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><defs><linearGradient id="mark" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#5468d4"/><stop offset="1" stopColor="#8ea0ff"/></linearGradient></defs>
    <rect width="30" height="30" rx="9" fill="url(#mark)"/><path d="M8 19.5l5-5 3.4 3.4L22 11.5M17.6 11h4.9v4.9" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}
const roles:Role[] = ["analyst","manager","editor"];
const cap=(text:string)=>text[0].toUpperCase()+text.slice(1);
// Queue tabs group the recorded stages by who has to act next.
const groups = {
  approval:{label:"Needs approval",stages:["awaiting_approval"]},
  progress:{label:"In progress",stages:["queued","investigating"]},
  waiting:{label:"Waiting",stages:["waiting","manual","blocked"]},
  closed:{label:"Closed",stages:["paid","closed","rejected","no_action"]},
} as const;
type Group = keyof typeof groups;
const caseTabs = [["","Summary"],["evidence","Evidence"],["verification","Verification"],["approval","Approval"],["history","History"]] as const;
const sumOf=(record:Record<string,number>|undefined,stages:readonly string[])=>stages.reduce((total,stage)=>total+(record?.[stage]??0),0);
const useTotals=()=>useQuery({queryKey:["overview"],queryFn:()=>api<Totals>("workspace/overview")});

function Shell({initialView}:{initialView:string[]}){
  const pathname=usePathname();
  const [role,setRole]=useState<Role>("analyst");
  const client=useQueryClient();
  const totals=useTotals();
  useEffect(()=>{
    // Poll the shared API until a durable change stream is available.
    const interval=window.setInterval(()=>{void client.invalidateQueries();},5000);
    return ()=>window.clearInterval(interval);

  },[client]);
  let [view,id,tab]=pathname?.split("/").filter(Boolean) ?? initialView;
  // Earlier addresses keep working after the sections were merged.
  if(view==="review") [view,id]=["claims","approval"];
  if(view==="audit") [view,id]=["claims",undefined as unknown as string];
  if(view==="learning") [view,id]=["agents","learning"];
  if(view==="scoreboard") view="performance";
  if(view==="cases") tab={review:"approval",trace:"history"}[tab]??tab;
  const active=view==="cases"?"/claims":"/"+(view??"");
  const group=(view==="claims"&&id&&id in groups?id:"approval") as Group;
  const title=view==="cases"&&id?id:view==="demo"?"Demo tools":sections.find(([url])=>url===active)?.[1];
  const tabs:{href:string;label:string;current:boolean;count?:number}[]=
    view==="claims"?Object.entries(groups).map(([key,g])=>({href:"/claims/"+key,label:g.label,current:key===group,count:totals.data&&sumOf(totals.data.stages,g.stages)})):
    view==="cases"&&id?caseTabs.map(([key,label])=>({href:"/cases/"+id+(key&&"/"+key),label,current:(tab??"")===key})):
    view==="agents"?[{href:"/agents",label:"Live",current:id!=="learning"},{href:"/agents/learning",label:"Learning",current:id==="learning"}]:[];
  const waitingCount=sumOf(totals.data?.stages,groups.approval.stages);
  const sidebar=useRef<HTMLElement>(null);
  useGSAP(()=>{gsap.from(sidebar.current,{x:-24,autoAlpha:0,duration:.8,ease:"power3.out"});},{scope:sidebar});
  return <div className="shell">
    <aside className="sidebar" ref={sidebar}>
      <Link href="/" className="brand" aria-label="ClaimForge landing page"><Mark/>ClaimForge</Link>
      <nav aria-label="Workspace navigation">{sections.map(([url,label,icon])=>
        <Link key={url} href={url} aria-current={active===url?"page":undefined}><Glyph name={icon}/>{label}
          {url==="/claims"&&waitingCount>0&&<b aria-label={waitingCount+" waiting for approval"}>{count(waitingCount)}</b>}</Link>)}</nav>
      <div className="side-foot"><Link href="/demo" aria-current={view==="demo"?"page":undefined}><Glyph name="demo"/>Demo tools</Link>
        <RoleMenu role={role} setRole={setRole}/></div>
    </aside>
    <div className="main-column">
      <header className="top"><div><h1>{title??"Page unavailable"}</h1>{subtitles[view]&&<p>{subtitles[view]}</p>}</div>
        {tabs.length>0&&<Tabs key={view} tabs={tabs}/>}
      </header>
      <main>
        {view==="platform" && <Home/>}
        {view==="claims" && <Queue key={group} group={group}/>}
        {view==="cases" && id && <CaseView key={id} id={id} tab={tab} role={role}/>}
        {view==="agents" && (id==="learning"?<Learning/>:<Agents/>)}
        {view==="performance" && <Performance/>}
        {view==="demo" && <Demo role={role}/>}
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

function RoleMenu({role,setRole}:{role:Role;setRole:(role:Role)=>void}){
  const [open,setOpen]=useState(false);
  const menu=useRef<HTMLDivElement>(null);
  useGSAP(()=>{if(open) gsap.from(".menu",{y:8,scale:.96,autoAlpha:0,duration:.22,ease:"power2.out",transformOrigin:"bottom left"});},{scope:menu,dependencies:[open]});
  return <div className="role-menu" ref={menu}>
    <button className="user" aria-haspopup="menu" aria-expanded={open} title="Change the demo reviewer role" onClick={()=>setOpen(!open)}>
      <i aria-hidden="true">{role.slice(0,2).toUpperCase()}</i><span>{cap(role)}<small>Demo reviewer</small></span></button>
    {open&&<div className="menu" role="menu" aria-label="Demo reviewer"><p>Demo reviewer</p>{roles.map(r=>
      <button key={r} role="menuitemradio" aria-checked={role===r} onClick={()=>{setRole(r);setOpen(false);}}>{cap(r)}{role===r&&<Check size={16}/>}</button>)}</div>}
  </div>;
}

function Panel({children,title,action,className=""}:{children:ReactNode;title?:ReactNode;action?:ReactNode;className?:string}){
  const ref=useRef<HTMLElement>(null);
  useRise(ref);
  return <section className={"panel "+className} ref={ref}>{title&&<div className="panel-heading"><h2>{title}</h2>{action}</div>}{children}</section>;
}
function ErrorText({error}:{error:Error}){return <p className="error" role="alert">{error.message}</p>;}
type Board = {planted_claims:number;detected_claims:number;flagged_claims:number;precision:number|null;recall:number|null;correct_action_rate:number|null;identified_cents:number;evaluated_lines:number;false_appeals:number;false_appeal_rate:number|null;expected_recovery_cents:number;recovered_cents:number;investigated_cases:number};
const pct=(value:number|null|undefined)=>value===null||value===undefined?"—":(value*100).toFixed(1)+"%";

type Insights={recovered_series:{at:string;cents:number}[];decisions:number;automatic:number;
  recent:{case_id:string;payer:string;outcome:string;recovered_cents:number;at:string;automatic:boolean}[];waiting_reasons:{label:string;cases:number}[];
  by_payer:{payer:string;cents:number;cases:number}[];by_reason:{rule:string;cases:number}[]};
const tabOf:Record<string,Group>={Recovered:"closed","Ready to recover":"approval","In progress":"progress",Waiting:"waiting","No recovery":"closed"};

function Home(){
  const overview=useTotals();
  const insights=useQuery({queryKey:["insights"],queryFn:()=>api<Insights>("workspace/insights")});
  const hero=useRef<HTMLDivElement>(null);
  useEntrance(hero,overview.data?"ready":"loading",select=>{
    gsap.from(select(".bar span"),{scaleX:0,transformOrigin:"left center",duration:.9,ease:"power3.out",stagger:.08,delay:.25});
    gsap.from(select(".bar-legend li"),{y:8,autoAlpha:0,duration:.4,stagger:.05,delay:.5});
  });
  if(overview.error) return <ErrorText error={overview.error}/>;
  if(!overview.data) return <p role="status">Loading totals…</p>;
  const data=overview.data, staged=data.stage_cents, more=insights.data;
  const of=(key:Group)=>({cases:sumOf(data.stages,groups[key].stages),cents:sumOf(staged,groups[key].stages)});
  const approval=of("approval");
  const bar=[["Recovered",data.recovered_cents,"#2fa24a"],["Ready to recover",approval.cents,"#5468d4"],["In progress",of("progress").cents,"#93a5f3"],
    ["Waiting",of("waiting").cents,"#f7b500"],["No recovery",sumOf(staged,["closed","rejected","no_action"]),"#b9c0d8"]] as const;
  const flagged=bar.reduce((total,[,cents])=>total+cents,0);
  return <div className="fill">
    <div className="dash" ref={hero}>
      <Panel className="hero">
        <span>Recovered for Bayview Diagnostics</span>
        <strong><CountUp value={data.recovered_cents} format={dollars}/></strong>
        <p>Out of {dollars(flagged)} flagged across {count(data.cases)} cases.
          {more&&more.decisions>0&&` ${count(more.automatic)} of ${count(more.decisions)} payer submissions needed no manual approval.`}</p>
        <div className="bar" role="img" aria-label={"Flagged dollars: "+bar.map(([label,cents])=>label+" "+money(cents)).join(", ")}>
          {bar.filter(([,cents])=>cents>0).map(([label,cents,color])=><span key={label} style={{flexGrow:cents,background:color}}/>)}</div>
        <ul className="bar-legend">{bar.map(([label,cents,color])=><li key={label}><Link href={"/claims/"+tabOf[label]}><i style={{background:color}}/>{label}<strong>{dollars(cents)}</strong></Link></li>)}</ul>
      </Panel>
      <Panel className="cta">
        <span>Waiting on your approval</span>
        <strong><CountUp value={approval.cents} format={dollars}/></strong>
        <p>{approval.cases?count(approval.cases)+" cases need a person.":"Nothing is waiting on you right now."}</p>
        {more&&more.waiting_reasons.length>0&&<div className="reasons">{more.waiting_reasons.slice(0,3).map(r=><div key={r.label}>{r.label}<b>{count(r.cases)}</b></div>)}</div>}
        <Link className="button solid" href="/claims/approval">Review and approve <ArrowRight size={16}/></Link>
      </Panel>
    </div>
    {insights.error&&<ErrorText error={insights.error}/>}
    {more&&<div className="dash three"><RecoveryChart series={more.recovered_series}/><Stuck data={more}/><Decisions items={more.recent}/></div>}
  </div>;
}

function RecoveryChart({series}:{series:Insights["recovered_series"]}){
  const chart=useRef<HTMLDivElement>(null);
  useEntrance(chart,String(series.length),select=>{
    const line=chart.current?.querySelector<SVGPathElement>("path.line");
    if(!line) return;
    const length=line.getTotalLength();
    gsap.fromTo(line,{strokeDasharray:length,strokeDashoffset:length},{strokeDashoffset:0,duration:1.4,ease:"power2.inOut",clearProps:"strokeDasharray,strokeDashoffset"});
    gsap.from(select("path.dot"),{autoAlpha:0,duration:.3,delay:1.3});
    gsap.from(select("path.area"),{autoAlpha:0,duration:.8,delay:.8});
  });
  const width=420, height=150, top=series.at(-1)?.cents||1;
  const points=[[0,height-10],...series.map((point,i)=>[(i+1)*width/series.length,height-10-point.cents/top*(height-24)])];
  const path=points.map(([x,y],i)=>{
    if(!i) return `M${x},${y}`;
    const [px,py]=points[i-1], mid=(px+x)/2;
    return `C${mid},${py} ${mid},${y} ${x},${y}`;
  }).join(" ");
  const time=(at?:string)=>at?new Date(at).toLocaleTimeString("en-US",{hour:"2-digit",minute:"2-digit"}):"";
  return <Panel title="Recovered over time"><div className="chart" ref={chart}>
    {series.length?<><svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={"Cumulative recovery, now "+dollars(top)}>
      <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#5468d4" stopOpacity=".28"/><stop offset="1" stopColor="#5468d4" stopOpacity="0"/></linearGradient></defs>
      {[0,1,2,3,4].map(i=><line key={i} x1="0" x2={width} y1={8+i*(height-16)/4} y2={8+i*(height-16)/4} stroke="#c3cdf0" strokeDasharray="8 8" vectorEffect="non-scaling-stroke"/>)}
      <path className="area" d={`${path} L${width},${height} L0,${height}Z`} fill="url(#area)"/>
      <path className="line" d={path} fill="none" stroke="#5468d4" strokeWidth="2.6" strokeLinecap="round" vectorEffect="non-scaling-stroke"/>
      {/* A zero-length round-capped stroke stays a circle however the chart is stretched. */}
      <path className="dot" d={`M${points.at(-1)![0]},${points.at(-1)![1]}h0`} stroke="#5468d4" strokeWidth="10" strokeLinecap="round" vectorEffect="non-scaling-stroke"/>
    </svg><div className="chart-axis"><span>{time(series[0].at)}</span><span>{time(series.at(-1)!.at)}</span></div></>:
    <p>Recoveries appear here as payers decide.</p>}
  </div></Panel>;
}

function Stuck({data}:{data:Insights}){
  const [by,setBy]=useState<"payer"|"reason">("payer");
  const rows=by==="payer"?data.by_payer.map(r=>({key:r.payer,label:payers[r.payer]??r.payer,size:r.cents,text:dollars(r.cents)})):
    data.by_reason.map(r=>({key:r.rule,label:rulesFor(r.rule),size:r.cases,text:count(r.cases)+" cases"}));
  const largest=Math.max(1,...rows.map(r=>r.size));
  const list=useRef<HTMLDivElement>(null);
  useEntrance(list,by,select=>{gsap.from(select(".meter i"),{scaleX:0,transformOrigin:"left center",duration:.7,ease:"power3.out",stagger:.06});});
  return <Panel title="Open money" action={<div className="segmented small" role="radiogroup" aria-label="Group open money by">
      {(["payer","reason"] as const).map(key=><button key={key} role="radio" aria-checked={by===key} onClick={()=>setBy(key)}>{cap(key)}</button>)}</div>}>
    <div className="meters" ref={list}>{rows.map(r=><div className="meter" key={r.key}><span>{r.label}</span><strong>{r.text}</strong><i style={{width:r.size/largest*100+"%"}}/></div>)}
      {!rows.length&&<p>No open cases.</p>}</div></Panel>;
}

function Decisions({items}:{items:Insights["recent"]}){
  const list=useRef<HTMLDivElement>(null);
  useEntrance(list,items.map(i=>i.case_id).join(),select=>{gsap.from(select("a"),{x:14,autoAlpha:0,duration:.45,ease:"power2.out",stagger:.06});});
  return <Panel title="Latest payer decisions" action={<Link className="more" href="/claims/closed">View all</Link>}><div className="rows decisions" ref={list}>
    {items.map(i=><Link key={i.case_id} href={"/cases/"+i.case_id}><em className={i.recovered_cents?"":"held"}>{i.recovered_cents?<Check size={15} strokeWidth={3}/>:<Minus size={15} strokeWidth={3}/>}</em>
      <span>{payers[i.payer]??i.payer}<small>{i.recovered_cents?"Overturned":"Denial upheld"}{i.automatic&&<span className="tag">Auto</span>}</small></span>
      <strong className={i.recovered_cents?"gain":""}>{i.recovered_cents?"+"+dollars(i.recovered_cents):"$0"}</strong></Link>)}
    {!items.length&&<p>No payer decisions yet. Approved cases appear here once the payer responds.</p>}</div></Panel>;
}

// A grid of dots where the first share are filled: shows a proportion without a chart.
function Units({share,tone=""}:{share:number;tone?:string}){
  const filled=Math.round(Math.max(0,Math.min(1,share))*120);
  return <div className="units" aria-hidden="true">{Array.from({length:120},(_,i)=><i key={i} className={i<filled?tone||"on":""}/>)}</div>;
}
function Performance(){
  const board=useQuery({queryKey:["scoreboard"],queryFn:()=>api<Board>("workspace/scoreboard")});
  const insights=useQuery({queryKey:["insights"],queryFn:()=>api<Insights>("workspace/insights")});
  if(board.error||insights.error) return <ErrorText error={(board.error??insights.error)!}/>;
  if(!board.data||!insights.data) return <p role="status">Loading performance…</p>;
  const b=board.data, more=insights.data;
  const right=Math.round((b.correct_action_rate??0)*b.evaluated_lines), cleared=b.flagged_claims-b.detected_claims;
  // Cases routed since approval by exception: sent automatically, approved by a person, or still waiting on one.
  const stopped=more.waiting_reasons.filter(r=>r.label!=="Verified before automatic approval");
  const routed=more.decisions+stopped.reduce((n,r)=>n+r.cases,0), share=routed?more.automatic/routed:0;
  const steps=[["Planted in the test data",b.expected_recovery_cents,""],["Found by the agents",b.identified_cents,""],["Paid by the payer",b.recovered_cents,"green"]] as const;
  return <div className="fill">
    <div className="tiles three">
      <Panel className="answer"><span>Does it catch the problems?</span><p className="say">Caught <b>{count(b.detected_claims)} of {count(b.planted_claims)}</b> real payment problems.</p><Units share={b.recall??0}/></Panel>
      <Panel className="answer"><span>Does it cry wolf?</span><p className="say"><b>{count(b.detected_claims)} of {count(b.flagged_claims)}</b> flags were real. The agents cleared the other {count(cleared)} themselves.</p><Units share={b.precision??0}/></Panel>
      <Panel className="answer"><span>Does it make the right call?</span><p className="say"><b className="good">{count(right)} of {count(b.evaluated_lines)}</b> claim lines got the right action, and <b className="good">{count(b.false_appeals)}</b> appeals were filed on correct denials.</p><Units share={b.correct_action_rate??0} tone="good"/></Panel>
    </div>
    <div className="dash even stretch">
      <Panel className="answer"><span>How much runs without a person?</span>
        <h2>{routed?pct(share).replace(".0","")+" of cases needed no manual approval":"No cases have been routed yet"}</h2>
        <div className="auto-bar" role="img" aria-label={"Automatic "+pct(share)+", goal 97%"}><i style={{width:share*100+"%"}}/><u/></div>
        <span>What still stops for a person</span>
        <div className="why">{stopped.map(r=><div key={r.label}>{r.label}<i><u style={{width:r.cases/Math.max(1,...stopped.map(x=>x.cases))*100+"%"}}/></i><b>{count(r.cases)}</b></div>)}
          {!stopped.length&&<p>Nothing is waiting on a person.</p>}</div>
        <p className="muted">Counts cases verified since approval by exception was switched on.</p></Panel>
      <Panel className="answer"><span>Does the money add up?</span><h2>From planted to paid</h2>
        <div className="steps">{steps.map(([label,cents,tone])=><div key={label} className={tone}>{label}<b>{dollars(cents)}</b><i style={{width:cents/Math.max(1,b.expected_recovery_cents)*100+"%"}}/></div>)}</div>
        <p className="muted">Measured against a hidden answer key that the agents cannot read. Paid only counts cases that were approved and submitted.</p></Panel>
    </div>
  </div>;
}

function Queue({group}:{group:Group}){
  const [payer,setPayer]=useState("");
  const [priority,setPriority]=useState("");
  const [sort,setSort]=useState(group==="approval"?"risk":"priority");
  const [advanced,setAdvanced]=useState<Record<string,string>>({});
  const [more,setMore]=useState(false);
  const [page,setPage]=useState(1);
  const [pageInput,setPageInput]=useState("1");
  const goToPage=(value:number)=>{setPage(value);setPageInput(String(value));};
  const stages=groups[group].stages, mixed=stages.length>1;
  const applied=Object.keys(advanced).length+(payer?1:0)+(priority?1:0);
  const params=new URLSearchParams({sort,limit:"8",stage:stages.join(","),...(payer?{payer}:{}),...(priority?{priority}:{}),page:String(page),...advanced});
  const result=useQuery({queryKey:["cases",params.toString()],staleTime:0,queryFn:()=>api<{items:Case[];next_cursor:string|null;page:number;total:number;total_pages:number}>("cases?"+params)});
  const resolvedPage=result.data?.page;
  useEffect(()=>{
    if(resolvedPage!==undefined){setPage(resolvedPage);setPageInput(String(resolvedPage));}
  },[resolvedPage]);
  const table=useRef<HTMLDivElement>(null);
  useEntrance(table,result.data?.items.map(item=>item.case_id).join()??"",select=>{gsap.from(select("tbody tr"),{y:10,autoAlpha:0,duration:.35,ease:"power2.out",stagger:.035});});
  return <Panel title={groups[group].label} action={<div className="actions">
        <label className="inline">Sort by<select aria-label="Sort by" value={sort} onChange={e=>{setSort(e.target.value);goToPage(1);}}><option value="risk">Dollars at risk</option><option value="priority">Priority</option></select></label>
        <button className="primary" aria-expanded={more} onClick={()=>setMore(!more)}><Filter size={16} fill="currentColor"/>Filters{applied ? ` (${applied})` : ""}</button></div>}>
      {more&&
        <form className="filters" onSubmit={e=>{
          e.preventDefault();const data=new FormData(e.currentTarget);
          const values=Object.fromEntries([...data].filter(([,value])=>String(value).trim()).map(([key,value])=>[key,String(value).trim()]));
          for(const field of ["min_cents","max_cents"]) if(values[field]) values[field]=String(Math.round(Number(values[field])*100));
          setAdvanced(values);goToPage(1);
        }}>
          <label>Payer<select aria-label="Payer" value={payer} onChange={e=>{setPayer(e.target.value);goToPage(1);}}><option value="">All payers</option>{Object.entries(payers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
          <label>Priority<select aria-label="Priority" value={priority} onChange={e=>{setPriority(e.target.value);goToPage(1);}}><option value="">All priorities</option><option value="P0">Urgent</option><option value="P1">Standard</option></select></label>
          <label>Screen reason<select name="reason"><option value="">All reasons</option>{Object.entries(rules).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label>CPT<input name="cpt" maxLength={5} /></label>
          <label>CARC<input name="carc" maxLength={4} /></label>
          <label>Minimum at risk ($)<input name="min_cents" type="number" min="0" step=".01"/></label>
          <label>Maximum at risk ($)<input name="max_cents" type="number" min="0" step=".01"/></label>
          <label>Due by<input name="due_by" type="date"/></label>
          <button className="primary">Apply filters</button>
          <button type="reset" onClick={()=>{setAdvanced({});setPayer("");setPriority("");goToPage(1);}}>Clear</button>
        </form>}
      {result.error?<ErrorText error={result.error}/>:!result.data?<p className="message" role="status">Loading cases…</p>:
      <><div className="table-scroll" ref={table}><table><thead><tr><th scope="col">Case</th><th scope="col">Payer</th><th scope="col">Flag</th>{mixed&&<th scope="col">Status</th>}{group!=="closed"&&<th scope="col">Priority</th>}<th scope="col">Filing deadline</th><th scope="col" className="numeric">At risk</th></tr></thead>
      <tbody>{result.data.items.map(item=><tr key={item.case_id}><td><Link className="case-link" href={"/cases/"+item.case_id}>{item.case_id}</Link></td><td>{payers[item.payer]??item.payer}</td><td className="clip">{item.reasons.map(rulesFor).join(" · ")}</td>
        {mixed&&<td><span className={"badge "+(stageTone[item.stage]??"neutral")}>{item.stage_label}</span></td>}{group!=="closed"&&<td><span className={item.priority==="P0"?"badge amber":"badge neutral"}>{item.priority==="P0"?"Urgent":"Standard"}</span></td>}<td>{item.deadline}</td><td className="numeric"><strong>{dollars(item.risk_cents)}</strong></td></tr>)}</tbody></table></div>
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

function CaseView({id,tab,role}:{id:string;tab?:string;role:Role}){
  const record=useQuery({queryKey:["case",id],queryFn:()=>api<Detail>("cases/"+id)});
  const claim=useQuery({queryKey:["claim",record.data?.claim_id],queryFn:()=>api<Claim>("claims/"+record.data?.claim_id),enabled:!!record.data});
  if(record.error||claim.error) return <ErrorText error={(record.error??claim.error)!}/>;
  if(!record.data||!claim.data) return <p role="status">Loading case…</p>;
  const item=record.data, data=claim.data;
  return <>
    <CaseStatus item={item} id={id} context={item.claim_id+" · "+(payers[data.payer]??data.payer)}/>
    {tab==="evidence"?<EvidenceTab claim={data}/>:tab==="verification"?<VerificationTab caseId={id}/>:tab==="approval"?<ApprovalTab role={role} caseId={id}/>:tab==="history"?<HistoryTab id={id}/>:
    <div className="case-layout">
      <Panel title="Claim lines" action={<span>Service {data.dos}</span>}><div className="table-scroll"><table><thead><tr><th scope="col">CPT</th><th scope="col">Adjustment</th><th scope="col" className="numeric">Expected</th><th scope="col" className="numeric">Paid</th><th scope="col" className="numeric">Shortfall</th></tr></thead>
      <tbody>{data.lines.map(line=>{const expected=Math.max(0,line.rate*line.units-line.patient);return <tr key={line.id}><td><strong>{line.cpt}</strong><small>{line.id}</small></td><td>{line.carc?"CARC "+line.carc:"—"}</td><td className="numeric">{money(expected)}</td><td className="numeric">{line.paid===null?"Pending":money(line.paid)}</td><td className="numeric"><strong>{money(Math.max(0,expected-(line.paid??0)))}</strong></td></tr>;})}</tbody></table></div>
      <div className="inner"><h2>Why it was flagged</h2>{item.reasons.map(f=><div className="finding" key={f.rule+f.line_id}><span className="badge neutral">{f.rule}</span><strong>{rulesFor(f.rule)}</strong><small>{f.line_id}</small></div>)}</div></Panel>
      <Rise className="tile"><span>{item.recovered_cents?"Recovered":"Amount at risk"}</span><strong className="big-money"><CountUp value={item.recovered_cents||item.risk_cents} format={money}/></strong>
        <p>Filing deadline <strong>{data.deadline}</strong></p>
        <Link className="button primary" href={"/cases/"+id+(item.stage==="awaiting_approval"?"/approval":"/verification")}>{item.stage==="awaiting_approval"?"Review and approve":"See verification"} <ArrowRight size={16}/></Link></Rise>
    </div>}
  </>;
}

function EvidenceTab({claim}:{claim:Claim}){
  const docs=useQuery({queryKey:["documents",claim.id],queryFn:()=>api<{documents:Evidence[]}>("claims/"+claim.id+"/documents")});
  const [evidence,setEvidence]=useState<string>();
  if(docs.error) return <ErrorText error={docs.error}/>;
  if(!docs.data) return <p role="status">Loading evidence…</p>;
  const documents=docs.data.documents;
  const selected=documents.find(doc=>doc.doc_id===evidence)??documents[0];
  if(!selected) return <Panel><p className="message">No supporting documents are stored for this claim.</p></Panel>;
  return <div className="split">
    <Panel title="Documents" action={<ClaimFormViewer claimId={claim.id}/>}><div className="inner">
      {documents.map(doc=><button className="doc" aria-pressed={selected.doc_id===doc.doc_id} onClick={()=>setEvidence(doc.doc_id)} key={doc.doc_id} title={doc.doc_id}><FileText size={17}/><span>{kindNames[doc.kind]??doc.kind.replaceAll("_"," ")}</span></button>)}</div></Panel>
    <Panel><div className="inner"><DocumentView document={selected} claim={claim}/></div></Panel>
  </div>;
}
const kindNames:Record<string,string> = {claim_form:"Claim form",remittance:"Remittance advice",authorization:"Authorization letter",requisition:"Lab requisition",contract:"Payer contract",result:"Lab result report",submission_receipt:"Submission receipt",coverage:"Eligibility record",policy:"Payer policy",clinical_record:"Clinical record"};

function CaseStatus({item,id,context}:{item:Detail;id:string;context:string}){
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
    <small>{context}</small>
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
    {verification.data.routing&&<div className={"status-banner wide "+(verification.data.routing.automatic?"green":"amber")}><div><strong>{verification.data.routing.automatic?"Submitted automatically":"Sent to a person"}</strong><span>{verification.data.routing.reason}</span></div></div>}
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

function ApprovalTab({role,caseId}:{role:Role;caseId:string}){
  const client=useQueryClient();
  const result=useQuery({queryKey:["case-review",caseId],queryFn:()=>api<{proposals:{id:string;payload:{investigation:unknown;plan:unknown};status:string;version:number;note:string;analyst:string|null}[];payer_decision:{payload:{outcome:string;recovered_cents:number}}|null}>("workspace/cases/"+caseId+"/review"),refetchInterval:3000});
  const act=useMutation({mutationFn:(body:{action:string;actor:string;role:Role;note?:string;version?:number})=>api("workspace/cases/"+caseId+"/review",role,body),onSuccess:()=>{client.invalidateQueries({queryKey:["case-review",caseId]});client.invalidateQueries();}});
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p role="status">Loading approval…</p>;
  const decision=result.data.payer_decision;
  return <div className="dash single">
    {decision&&<div className={"status-banner "+(decision.payload.recovered_cents?"green":"neutral")} role="status"><div><strong>Simulated payer: {decision.payload.outcome.replaceAll("_"," ")}</strong><span>Recovered {money(decision.payload.recovered_cents)}</span></div></div>}
    {result.data.proposals.length===0&&<Panel title="No proposal to approve"><div className="inner"><p>A proposal appears here once the investigation has been independently verified.</p>
      <button onClick={()=>act.mutate({action:"create",actor:role,role})}>Create review from verified investigation</button></div></Panel>}
    {result.data.proposals.map(p=><Panel key={p.id} title={p.id} action={<span className="badge blue">{states[p.status]??p.status.replaceAll("_"," ")}</span>}><div className="inner">
      {p.analyst==="auto-approval"?<p>Approved and submitted automatically. {p.note}</p>:
      <label className="review-note">Review note<input id={"note-"+p.id} defaultValue={p.note}/></label>}
      {p.analyst!=="auto-approval"&&<div className="actions">{p.status==="pending"&&<><button className="primary" onClick={()=>act.mutate({action:"approve",actor:role,role,version:p.version})}>Approve</button><button onClick={()=>act.mutate({action:"edit",actor:role,role,version:p.version,note:(document.getElementById("note-"+p.id) as HTMLInputElement)?.value})}>Save editor note</button><button onClick={()=>act.mutate({action:"reject",actor:role,role,version:p.version,note:(document.getElementById("note-"+p.id) as HTMLInputElement)?.value})}>Reject</button></>}
      {p.status==="needs_manager"&&role==="manager"&&<button className="primary" onClick={()=>act.mutate({action:"approve",actor:role,role,version:p.version})}>Manager approve</button>}<button disabled={p.status!=="approved"||act.isPending} onClick={()=>act.mutate({action:"submit",actor:role,role,version:p.version})}>Submit to simulated payer</button></div>}
      {p.status==="needs_manager"&&role!=="manager"&&<p className="muted">Above $5,000: switch the demo reviewer to Manager for the second approval.</p>}
      {act.error&&<ErrorText error={act.error as Error}/>}
      <details><summary>Proposal and evidence as submitted</summary><pre>{JSON.stringify(p.payload.plan,null,2)}</pre></details>
    </div></Panel>)}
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
  critic:[63,50,"Critic"],validator:[76,50,"Validator"],auto:[92,27,"Submitted automatically"],human:[92,73,"Human review"]};
const tracks=[["intake","screening"],["screening","resolution"],["resolution","coverage"],["resolution","audit"],["resolution","evidence"],["coverage","critic"],["audit","critic"],["evidence","critic"],
  ["critic","validator"],["validator","auto"],["validator","human"]];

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
    auto:automatic?"done":"todo",human:checked&&!automatic?(item.stage==="awaiting_approval"?"now":"done"):"todo"};
  for(const name of ["coverage","audit","evidence"]) step[name]=finished?(visited.has(name)?"done":"skip"):"todo";
  const outcome=item.recovered_cents?"+"+dollars(item.recovered_cents)+" recovered":item.stage==="closed"?"denial upheld":"";
  const note:Record<string,string>={intake:"",screening:item.reasons.length+" rules flagged",
    resolution:finished?(result?.proposal?.action.replaceAll("_"," ")??"no action proposed"):route.data.task_id?"investigating":"queued",
    critic:checked?checked.reviews.reduce((n,r)=>n+(r.critique?.concerns.length??0),0)+" concerns":review==="skip"?"nothing to review":"",
    validator:checked?[...new Set(checked.reviews.map(r=>r.verification.verdict.replaceAll("_"," ")))].join(", "):"",
    auto:automatic?(outcome||"sent to the payer"):"",human:step.human==="todo"?"":(outcome||item.stage_label.toLowerCase())};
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
const listTabs={all:"All",approval:"Need you",closed:"Done"} as const;
function Agents(){
  const result=useQuery({queryKey:["agents"],refetchInterval:2000,queryFn:()=>api<{agents:AgentInfo[]}>("workspace/agents")});
  const totals=useTotals();
  const feed=useQuery({queryKey:["activity"],refetchInterval:3000,queryFn:()=>api<{items:{case_id:string;payer:string;risk_cents:number;stage:string;stage_label:string}[]}>("workspace/activity?limit=40")});
  const [show,setShow]=useState<keyof typeof listTabs>("all");
  if(result.error) return <ErrorText error={result.error}/>;
  if(!result.data) return <p role="status">Loading agents…</p>;
  const by=Object.fromEntries(result.data.agents.map(a=>[a.name,a]));
  const stages=totals.data?.stages;
  const active=(name:string)=>name==="screening"?(stages?.queued??0):(by[name]?.running??0)+(by[name]?.queued??0);
  const done=(name:string)=>name==="screening"?(totals.data?.cases??0):(by[name]?.completed??0);
  const doing=(name:string)=>name==="screening"?"Screening new claims":(by[name]?.recent.find(t=>t.state==="running")?.skill??by[name]?.skills[0]??"working").replaceAll("_"," ");
  const curve=(a:string,b:string,bend:number)=>{const [x1,y1]=seats[a],[x2,y2]=seats[b];return `M${x1},${y1} Q${(x1+x2)/2},${(y1+y2)/2+bend} ${x2},${y2}`;};
  const rows=(feed.data?.items??[]).filter(i=>show==="all"||(show==="approval"?i.stage==="awaiting_approval":groups.closed.stages.includes(i.stage as never))).slice(0,8);
  const stats=[["In flight",sumOf(stages,groups.progress.stages),""],["Need you",sumOf(stages,groups.approval.stages),"hot"],["Waiting",sumOf(stages,groups.waiting.stages),""],["Done",sumOf(stages,groups.closed.stages),""]] as const;
  return <div className="agents">
    <Panel><div className="floor"><div className="floor-box">
      <svg viewBox="0 0 1000 800" aria-hidden="true">{links.map(([a,b,bend])=><g key={a+b}><path d={curve(a,b,bend)}/>
        {active(b)>0&&<circle r="6" fill={bots[b]}><animateMotion dur="1.6s" repeatCount="indefinite" path={curve(a,b,bend)}/></circle>}</g>)}</svg>
      {Object.entries(seats).map(([name,[x,y]])=>{const busy=active(name);
        return <div key={name} className={"seat"+(busy?" busy":"")} style={{left:x/10+"%",top:y/8+"%","--c":bots[name]} as CSSProperties}>
          {busy>0&&<span className="doing"><span>{cap(doing(name))}</span>{busy>1&&<b>+{busy-1}</b>}</span>}
          <Bot name={name} working={busy>0} off={name!=="screening"&&by[name]?.online===false}/>
          <strong>{cap(name)}</strong><small>{count(busy)} active · {count(done(name))} done</small></div>;})}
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
function Learning(){
  const result=useQuery({queryKey:["learning"],queryFn:()=>api<{instructions:{agent:string;version:number;run_id:string}[];benchmarks:{run_id:string;payload:{accepted:boolean}}[]}>("workspace/learning")});
  if(result.error) return <ErrorText error={result.error}/>;
  return <div className="dash even">
    <Panel title="Instruction updates"><div className="rows">{result.data?.instructions.map(v=><a key={v.agent+v.version}><span>{cap(v.agent)} · version {v.version}</span><strong>{v.run_id}</strong></a>)}
      {!result.data?.instructions.length&&<p>No instruction changes have been published. Agents are using their baseline instructions.</p>}</div></Panel>
    <Panel title="Benchmark decisions"><div className="rows">{result.data?.benchmarks.map(b=><a key={b.run_id}><span>{b.run_id}</span><span className={"badge "+(b.payload.accepted?"green":"red")}>{b.payload.accepted?"Accepted":"Rejected"}</span></a>)}
      {!result.data?.benchmarks.length&&<p>No benchmark runs have been recorded.</p>}</div></Panel></div>;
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
  return <Panel title="Generate synthetic claims"><form className="inner stack" onSubmit={e=>{e.preventDefault();mutation.mutate({count:amount,seed});}}>
      <p>Save claims and supporting documents to the shared database, then screen them for discrepancies.</p>
      <label>Number of claims<input type="number" min={1} max={500} required value={amount} disabled={busy} onChange={e=>setAmount(Number(e.target.value))}/></label>
      <label>Dataset seed<input type="number" min={0} max={2147483647} required value={seed} disabled={busy} onChange={e=>setSeed(Number(e.target.value))}/></label>
      <p className="muted">Seed 42 includes the authorization and underpayment demonstration case. Repeat the same seed to reuse the same claims, or choose another seed for a new dataset.</p>
      <button className="primary" disabled={busy}>{busy?"Generating and screening…":"Generate claims"}</button>
      {mutation.error&&<><ErrorText error={mutation.error}/><p>Some claims may already have been saved. Retry with the same seed and count to finish without duplicates.</p></>}
      {mutation.data&&<div role="status"><p>{mutation.data.created} new claims saved · {mutation.data.existing} already present · {mutation.data.flagged} flagged cases.</p>
        <p>Screening is complete. Flagged cases are queued for investigation; the agent worker processes them separately.</p>
        <div className="actions"><Link className="button" href="/claims/progress">Open cases</Link>
        {mutation.data.case_id&&<Link className="button primary" href={"/cases/"+mutation.data.case_id}>Open generated case</Link>}</div>
      </div>}
    </form></Panel>;
}
