import Link from "next/link";
import { Activity, ArrowRight, ArrowUpRight, ClipboardCheck, FileSearch, ListFilter } from "lucide-react";
import "./landing.css";

const steps = [
  { icon: ListFilter, title: "Find the claims worth reviewing", copy: "Filter denials and underpayments by payer, filing deadline, and dollars at risk." },
  { icon: FileSearch, title: "See why a claim was flagged", copy: "Compare expected and actual payments. Open the contract and authorization evidence in the same case." },
  { icon: ClipboardCheck, title: "Review before submission", copy: "Send the proposed appeal through analyst and manager review, then track the payer decision." },
];

export default function LandingPage() {
  return (
    <div className="landing">
      <header className="landing-header">
        <Link href="/" className="landing-brand"><span><Activity size={20} /></span>ClaimForge</Link>
        <nav aria-label="Site navigation">
          <a className="landing-workflow" href="#workflow">How it works</a>
          <Link className="landing-nav-cta" href="/platform">Open platform <ArrowUpRight size={16} /></Link>
        </nav>
      </header>
      <main className="landing-main">
        <section className="landing-hero" aria-labelledby="landing-title">
          <div className="landing-copy">
            <span className="landing-eyebrow">Revenue recovery for diagnostic labs</span>
            <h1 id="landing-title">Find what your<br />lab is owed.</h1>
            <p>Investigate denied and underpaid claims, review the evidence, and see which appeals are ready to submit.</p>
            <Link className="landing-cta" href="/platform">Open workspace <ArrowRight size={18} /></Link>
          </div>
          <aside className="landing-case" aria-label="Example claim">
            <div className="landing-case-header">
              <span>CASE-0042</span><span className="landing-case-badge">Synthetic case</span>
            </div>
            <p className="landing-case-label">Amount at risk</p>
            <p className="landing-case-value">$5,458.12</p>
            <dl>
              <div><dt>Authorization denial</dt><dd>$5,420.00</dd></div>
              <div><dt>Contract underpayment</dt><dd>$38.12</dd></div>
            </dl>
            <Link href="/cases/CASE-0042">Walk through this case <ArrowUpRight size={16} /></Link>
          </aside>
        </section>
        <section className="landing-process" id="workflow" aria-labelledby="workflow-title">
          <h2 id="workflow-title">From payment discrepancy to payer decision</h2>
          <div className="landing-steps">
            {steps.map(({ icon: Icon, title, copy }) => (
              <article key={title}><Icon size={23} /><h3>{title}</h3><p>{copy}</p></article>
            ))}
          </div>
        </section>
      </main>
      <footer className="landing-footer"><span>ClaimForge</span><p>Demo workspace with synthetic claims.</p></footer>
    </div>
  );
}
