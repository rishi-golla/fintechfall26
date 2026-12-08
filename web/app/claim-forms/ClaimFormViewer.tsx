"use client";

// Self-contained "view claim form" button and overlay. Drop <ClaimFormViewer claimId={...}/> anywhere.
import { useState } from "react";
import { createPortal } from "react-dom";
import { nextTemplate, renderClaimForm, templates, type ClaimFormData } from "./templates";

let previous:number|null=null; // kept across cases so consecutive clicks always differ

export function ClaimFormViewer({claimId}:{claimId:string}){
  const [view,setView]=useState<{index:number;data:ClaimFormData}>();
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(false);

  async function open(){
    setLoading(true);setError("");
    try{
      const response=await fetch("/api/claims/"+claimId+"/form",{cache:"no-store"});
      if(!response.ok) throw new Error("Claim form unavailable ("+response.status+")");
      const data=await response.json() as ClaimFormData;
      previous=nextTemplate(previous);
      setView({index:previous,data});
    }catch(cause){setError(cause instanceof Error?cause.message:"Claim form unavailable");}
    finally{setLoading(false);}
  }

  return <>
    <button type="button" onClick={open} disabled={loading}>{loading?"Opening…":"View claim form"}</button>
    {error&&<p role="alert">{error}</p>}
    {/* Portal to body: an animated or transformed parent would otherwise trap the overlay. */}
    {view&&createPortal(<div role="dialog" aria-modal="true" aria-label={templates[view.index].name}
      onClick={()=>setView(undefined)} onKeyDown={event=>{if(event.key==="Escape") setView(undefined);}}
      style={{position:"fixed",inset:0,zIndex:1000,background:"rgba(20,24,30,.7)",display:"flex",flexDirection:"column",alignItems:"center",padding:24,gap:10}}>
      <div onClick={event=>event.stopPropagation()} style={{display:"flex",gap:10,alignItems:"center",color:"#fff"}}>
        <strong>{templates[view.index].name}</strong>
        <button type="button" autoFocus onClick={()=>setView(undefined)}
          style={{background:"#fff",color:"#111",border:0,borderRadius:6,padding:"6px 14px",cursor:"pointer"}}>Close</button>
      </div>
      <iframe title={templates[view.index].name} sandbox="" srcDoc={renderClaimForm(view.index,view.data)}
        style={{width:"min(850px,100%)",flex:1,border:0,background:"#fff"}}/>
    </div>,document.body)}
  </>;
}
