"use client";

// Self-contained printed claim form. Drop <ClaimFormViewer claimId={...}/> anywhere.
import { useQuery } from "@tanstack/react-query";
import { renderClaimForm, templateFor, templates, type ClaimFormData } from "./templates";

export function ClaimFormViewer({claimId}:{claimId:string}){
  const form=useQuery({queryKey:["claim-form",claimId],queryFn:async()=>{
    const response=await fetch("/api/claims/"+claimId+"/form",{cache:"no-store"});
    if(!response.ok) throw new Error("Claim form unavailable ("+response.status+")");
    return await response.json() as ClaimFormData;
  }});
  if(form.error) return <p role="alert">{form.error.message}</p>;
  if(!form.data) return <p role="status">Loading claim form…</p>;
  const index=templateFor(claimId);
  return <iframe title={templates[index].name} sandbox="" srcDoc={renderClaimForm(index,form.data)}
    style={{display:"block",width:"100%",height:"75vh",minHeight:480,border:"1px solid #d5daee",borderRadius:12,background:"#fff"}}/>;
}
