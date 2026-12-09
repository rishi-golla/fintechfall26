import Link from "next/link";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import "./landing.css";

const steps = [
  { title: "Find the claims worth reviewing", copy: "Filter denials and underpayments by payer, filing deadline, and dollars at risk." },
  { title: "See why a claim was flagged", copy: "Compare expected and actual payments. Open the contract and authorization evidence in the same case." },
  { title: "Verify, then submit automatically", copy: "Independent agents check every proposal. What passes is sent to the payer, and you track the decision." },
];

export default function LandingPage() {
  return (
    <div className="landing">
      <header className="landing-header">
        <Link href="/" className="landing-brand"><img src="/claimforge.png" alt="ClaimForge"/></Link>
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
            <p>Investigate denied and underpaid claims, review the evidence, and see which appeals were submitted.</p>
            <Link className="landing-cta" href="/platform">Open workspace <ArrowRight size={18} /></Link>
          </div>
          <aside className="landing-case" aria-label="Example claim">
            <div className="landing-case-header">
              <span>CASE-0042</span><span className="landing-case-badge">Example case</span>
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
            {steps.map(({ title, copy }, index) => (
              <article key={title}><span>0{index + 1}</span><h3>{title}</h3><p>{copy}</p></article>
            ))}
          </div>
        </section>
      </main>
      <footer className="landing-footer"><img className="landing-footmark" src="/claimforge.png" alt="ClaimForge"/><p>Claims recovery for diagnostic labs.</p></footer>
    </div>
  );
}
