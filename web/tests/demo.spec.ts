import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// The workspace is exercised against recorded API shapes, so these tests need no database or agents.
const caseId = "CASE-TEST-10423", claimId = "CLM-TEST-10423";
const fixtures: Record<string, unknown> = {
  "workspace/overview": {claims: 1000, cases: 540, risk_cents: 3811000, urgent: 3, recovered_cents: 4821000,
    stages: {investigating: 4, waiting: 9, blocked: 2, rejected: 10, paid: 200, closed: 12},
    stage_cents: {investigating: 930000, waiting: 611000, blocked: 230000, rejected: 1018000, paid: 4821000, closed: 12000}},
  "workspace/insights": {decisions: 212, wins: 193, automatic: 200,
    expiring: {cents: 728000, cases: 2}, week: {cents: 421000, previous_cents: 356800},
    held: [
      {case_id: caseId, payer: "golden-state", reason: "R-05", cpt: "81479", why: "Failed the independent checks", deadline: "2026-12-13", cents: 542000},
      {case_id: "CASE-TEST-10424", payer: "pacific-shield", reason: "R-08", cpt: "80053", why: "Could not be verified", deadline: "2026-12-10", cents: 186000}],
    recovered_series: [{at: "2026-11-07T10:00:00Z", cents: 1200000}, {at: "2026-12-06T10:00:00Z", cents: 4821000}],
    recent: [{case_id: caseId, payer: "pacific-shield", outcome: "overturned", recovered_cents: 84000, at: "2026-12-06T10:00:00Z", automatic: true}],
    by_payer: [{payer: "golden-state", cents: 1420000, cases: 6}], by_reason: [{rule: "R-01", cases: 9}]},
  "cases": {items: [{case_id: caseId, claim_id: claimId, payer: "golden-state", stage: "rejected", stage_label: "Verification rejected",
    priority: "P1", status: "rejected", risk_cents: 542000, deadline: "2027-01-01", reasons: ["R-01", "R-05"]}],
    next_cursor: null, page: 1, total: 1, total_pages: 1},
  ["cases/" + caseId]: {case_id: caseId, claim_id: claimId, payer: "golden-state", stage: "rejected", stage_label: "Verification rejected",
    priority: "P1", status: "rejected", risk_cents: 542000, deadline: "2027-01-01", recovered_cents: 0, note: null, retryable: false,
    reasons: [{rule: "R-01", line_id: "LINE-1", cents: 542000, evidence_refs: []}]},
  ["claims/" + claimId]: {id: claimId, patient_id: "PAT-1", payer: "golden-state", deadline: "2027-01-01", dos: "2026-09-01",
    lines: [{id: "LINE-1", cpt: "81479", units: 1, rate: 542000, patient: 0, paid: 0, carc: "197"}]},
  ["claims/" + claimId + "/form"]: {claim_id: claimId, member_id: "M-1", group_number: "G-1",
    service_date: "2026-09-01", submitted_date: "2026-09-02",
    patient: {name: "Test Patient", birth_date: "1980-01-01", sex: "F", street: "1 Main St", city: "Springfield, IL 62701"},
    payer: {name: "Golden State Health Plan", po_box: "PO Box 1", city: "Sacramento, CA 94203"},
    provider: {name: "Bayview Diagnostics", street: "2 Lab Way", city: "Oakland, CA 94607", npi: "1234567890", tax_id: "12-3456789"},
    diagnoses: ["R79.89"], authorization_number: "AUTH-1", total_cents: 542000,
    lines: [{cpt: "81479", description: "Unlisted molecular pathology", units: 1, charge_cents: 542000, diagnosis: "R79.89"}]},
  ["claims/" + claimId + "/documents"]: {documents: [{doc_id: "DOC-AUTH-1", kind: "authorization",
    text: "SYNTHETIC AUTHORIZATION LETTER\nAuthorization number: AUTH-1\nStatus: Approved\nProcedure (CPT): 81479"}]},
  ["cases/" + caseId + "/verification"]: {integrity_ok: true, routing: {automatic: false, reason: "The proposal failed the independent checks."},
    reviews: [{proposal: {proposal_id: "P-1", action: "appeal", expected_recovery_usd: "5420"}, critique: {concerns: []},
      verification: {verdict: "rejected", model_review: {supported: false, reason: "The authorization letter does not cover this line.", model: "test"},
        checks: [{check_id: "V-01", name: "Proposal findings resolve", ok: true, severity: "hard"},
          {check_id: "V-03", name: "Evidence covers every claimed line", ok: false, severity: "hard"}]}}]},
  ["workspace/cases/" + caseId + "/review"]: {payer_decision: null,
    proposals: []},
  ["workspace/routing/" + caseId]: {task_id: "task-1", attempts: 1, status: "rejected", state: "TASK_STATE_COMPLETED", last_error: null},
  ["cases/" + caseId + "/audit"]: {integrity_ok: true, events: 3, head_hash: "abc123"},
};

async function mockApi(page: Page) {
  await page.route("**/api/**", async route => {
    const request = route.request(), url = new URL(request.url());
    const path = url.pathname.replace(/^\/api\//, "");
    if (request.method() === "POST") return route.fulfill({json: {ok: true}});
    return path in fixtures ? route.fulfill({json: fixtures[path]}) : route.fulfill({status: 404, json: {detail: "Not found in test fixtures"}});
  });
}

test("home shows money recovered and leads to the cases the checks held back", async ({page}) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "Find what your lab is owed."})).toBeVisible();
  await page.getByRole("link", {name: "Open workspace"}).click();
  await expect(page).toHaveURL("/platform");
  await expect(page.getByRole("heading", {name: "Home", level: 1})).toBeVisible();
  // Summary figures are whole dollars: recovered, then what the checks held back.
  await expect(page.locator(".hero-money strong")).toHaveText("$48,210");
  await expect(page.getByRole("heading", {name: "12 cases held back by the checks · $12,480"})).toBeVisible();
  await expect(page.getByText("193 of 212 submissions paid")).toBeVisible();
  await expect(page.getByText("Failed the independent checks")).toBeVisible();
  const queued = page.waitForRequest(request => (new URL(request.url()).searchParams.get("stage") ?? "").includes("closed"));
  await page.getByRole("link", {name: "See closed"}).click();
  await queued;
  await expect(page).toHaveURL("/claims/closed");
  await expect(page.getByRole("navigation", {name: "Page sections"}).getByRole("link", {name: /Closed/})).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("row").nth(1)).toContainText(caseId);
  await expect(page.getByRole("row").nth(1)).toContainText("$5,420");
});

test("a case keeps its detail in tabs and shows why nothing was sent", async ({page}) => {
  await mockApi(page);
  await page.goto("/cases/" + caseId);
  await expect(page.getByRole("heading", {name: caseId, level: 1})).toBeVisible();
  await expect(page.getByText("CARC 197")).toBeVisible();
  await expect(page.getByText("The proposal did not pass independent verification, so nothing was sent.")).toBeVisible();
  const tabs = page.getByRole("navigation", {name: "Page sections"});
  await tabs.getByRole("link", {name: "Documents"}).click();
  await expect(page.getByRole("button", {name: /Claim form/})).toBeVisible();
  await page.getByRole("button", {name: /Insurer payment/}).click();
  await expect(page.locator("iframe[title='Insurer payment']")).toBeVisible();
  await tabs.getByRole("link", {name: "Verification"}).click();
  await expect(page.getByText("Not submitted")).toBeVisible();
  await expect(page.getByText("The proposal failed the independent checks.")).toBeVisible();
  await expect(page.getByText("reasoning not supported")).toBeVisible();
  await expect(page.getByText("1 checks passed")).toBeVisible();
  await tabs.getByRole("link", {name: "History"}).click();
  await expect(page.getByText("Integrity intact")).toBeVisible();
  await tabs.getByRole("link", {name: "Submission"}).click();
  await expect(page.getByText("Nothing has been sent for this case.")).toBeVisible();
});

test("home has no accessibility violations", async ({page}, testInfo) => {
  await mockApi(page);
  await page.goto("/platform");
  await expect(page.locator(".hero-money strong")).toHaveText("$48,210");
  await expect(page.getByRole("heading", {name: /held back by the checks/})).toBeVisible();
  // Let the entrance animations finish so contrast is measured on the settled page.
  await page.waitForTimeout(2500);
  const accessibility = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  await testInfo.attach("axe", {body: JSON.stringify(accessibility.violations), contentType: "application/json"});
  expect(accessibility.violations.map(violation => violation.id + ": " + violation.nodes.map(node => node.target.join(" ")).join(" | "))).toEqual([]);
});
