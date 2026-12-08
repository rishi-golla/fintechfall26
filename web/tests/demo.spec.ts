import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// The workspace is exercised against recorded API shapes, so these tests need no database or agents.
const caseId = "CASE-TEST-10423", claimId = "CLM-TEST-10423";
const fixtures: Record<string, unknown> = {
  "workspace/overview": {claims: 1000, cases: 540, risk_cents: 3811000, urgent: 3, recovered_cents: 4821000,
    stages: {awaiting_approval: 12, investigating: 4, waiting: 9, paid: 200, closed: 12},
    stage_cents: {awaiting_approval: 1248000, investigating: 930000, waiting: 611000, paid: 4821000, closed: 1030000}},
  "workspace/insights": {decisions: 212, wins: 193, automatic: 200,
    expiring: {cents: 728000, cases: 2}, week: {cents: 421000, previous_cents: 356800},
    needs_you: [
      {case_id: caseId, payer: "golden-state", reason: "R-05", cpt: "81479", why: "Above the $1,000 limit", deadline: "2026-12-13", cents: 542000},
      {case_id: "CASE-TEST-10424", payer: "pacific-shield", reason: "R-08", cpt: "80053", why: "Model review flagged it", deadline: "2026-12-10", cents: 186000}],
    waiting_reasons: [{label: "Above the $1,000 limit", cases: 7}, {label: "Flagged by model review", cases: 3}],
    recovered_series: [{at: "2026-11-07T10:00:00Z", cents: 1200000}, {at: "2026-12-06T10:00:00Z", cents: 4821000}],
    recent: [{case_id: caseId, payer: "pacific-shield", outcome: "overturned", recovered_cents: 84000, at: "2026-12-06T10:00:00Z", automatic: true}],
    by_payer: [{payer: "golden-state", cents: 1420000, cases: 6}], by_reason: [{rule: "R-01", cases: 9}]},
  "cases": {items: [{case_id: caseId, claim_id: claimId, payer: "golden-state", stage: "awaiting_approval", stage_label: "Awaiting approval",
    priority: "P1", status: "needs_review", risk_cents: 542000, deadline: "2027-01-01", reasons: ["R-01", "R-05"]}],
    next_cursor: null, page: 1, total: 1, total_pages: 1},
  ["cases/" + caseId]: {case_id: caseId, claim_id: claimId, payer: "golden-state", stage: "awaiting_approval", stage_label: "Awaiting approval",
    priority: "P1", status: "needs_review", risk_cents: 542000, deadline: "2027-01-01", recovered_cents: 0, note: null, retryable: false,
    reasons: [{rule: "R-01", line_id: "LINE-1", cents: 542000, evidence_refs: []}]},
  ["claims/" + claimId]: {id: claimId, patient_id: "PAT-1", payer: "golden-state", deadline: "2027-01-01", dos: "2026-09-01",
    lines: [{id: "LINE-1", cpt: "81479", units: 1, rate: 542000, patient: 0, paid: 0, carc: "197"}]},
  ["claims/" + claimId + "/documents"]: {documents: [{doc_id: "DOC-AUTH-1", kind: "authorization",
    text: "SYNTHETIC AUTHORIZATION LETTER\nAuthorization number: AUTH-1\nStatus: Approved\nProcedure (CPT): 81479"}]},
  ["cases/" + caseId + "/verification"]: {integrity_ok: true, routing: {automatic: false, reason: "$5,420.00 is above the $1,000 automatic limit."},
    reviews: [{proposal: {proposal_id: "P-1", action: "appeal", expected_recovery_usd: "5420"}, critique: {concerns: []},
      verification: {verdict: "needs_review", model_review: {supported: true, reason: "The authorization letter supports the appeal.", model: "test"},
        checks: [{check_id: "V-01", name: "Proposal findings resolve", ok: true, severity: "hard"},
          {check_id: "P-003", name: "High-value proposal requires human review", ok: false, severity: "soft"}]}}]},
  ["workspace/cases/" + caseId + "/review"]: {payer_decision: null,
    proposals: [{id: "PROP-" + caseId, payload: {investigation: {}, plan: {}}, status: "pending", version: 1, note: "", analyst: null}]},
  ["workspace/routing/" + caseId]: {task_id: "task-1", attempts: 1, status: "needs_review", state: "TASK_STATE_COMPLETED", last_error: null},
  ["cases/" + caseId + "/audit"]: {integrity_ok: true, events: 3, head_hash: "abc123"},
};

async function mockApi(page: Page, posts: {path: string; role: string | null; body: unknown}[] = []) {
  await page.route("**/api/**", async route => {
    const request = route.request(), url = new URL(request.url());
    const path = url.pathname.replace(/^\/api\//, "");
    if (request.method() === "POST") {
      posts.push({path, role: request.headers()["x-demo-role"] ?? null, body: request.postDataJSON()});
      return route.fulfill({json: {proposal_id: "PROP-" + caseId, status: "needs_manager"}});
    }
    return path in fixtures ? route.fulfill({json: fixtures[path]}) : route.fulfill({status: 404, json: {detail: "Not found in test fixtures"}});
  });
}

test("home shows money recovered and leads to the cases that need a person", async ({page}) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "Find what your lab is owed."})).toBeVisible();
  await page.getByRole("link", {name: "Open workspace"}).click();
  await expect(page).toHaveURL("/platform");
  await expect(page.getByRole("heading", {name: "Home", level: 1})).toBeVisible();
  // Summary figures are whole dollars: recovered, then what waits on a person.
  await expect(page.locator(".hero-money strong")).toHaveText("$48,210");
  await expect(page.getByRole("heading", {name: "12 cases need you · $12,480"})).toBeVisible();
  await expect(page.getByText("193 of 212 submissions paid")).toBeVisible();
  await expect(page.getByText("Above the $1,000 limit")).toBeVisible();
  const queued = page.waitForRequest(request => new URL(request.url()).searchParams.get("stage") === "awaiting_approval");
  await page.getByRole("link", {name: "See all"}).click();
  await queued;
  await expect(page).toHaveURL("/claims/approval");
  await expect(page.getByRole("navigation", {name: "Page sections"}).getByRole("link", {name: /Needs approval/})).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("row").nth(1)).toContainText(caseId);
  await expect(page.getByRole("row").nth(1)).toContainText("$5,420");
});

test("a case keeps its detail in tabs and approval uses the chosen reviewer role", async ({page}) => {
  const posts: {path: string; role: string | null; body: unknown}[] = [];
  await mockApi(page, posts);
  await page.goto("/cases/" + caseId);
  await expect(page.getByRole("heading", {name: caseId, level: 1})).toBeVisible();
  await expect(page.getByText("CARC 197")).toBeVisible();
  const tabs = page.getByRole("navigation", {name: "Page sections"});
  await tabs.getByRole("link", {name: "Evidence"}).click();
  await expect(page.getByRole("article", {name: "Authorization letter"})).toContainText("AUTH-1");
  await tabs.getByRole("link", {name: "Verification"}).click();
  await expect(page.getByText("Sent to a person")).toBeVisible();
  await expect(page.getByText("$5,420.00 is above the $1,000 automatic limit.")).toBeVisible();
  await expect(page.getByText("The authorization letter supports the appeal.")).toBeVisible();
  await expect(page.getByText("1 checks passed")).toBeVisible();
  await tabs.getByRole("link", {name: "History"}).click();
  await expect(page.getByText("Integrity intact")).toBeVisible();
  await tabs.getByRole("link", {name: "Approval"}).click();
  await page.getByRole("button", {name: /Demo reviewer/}).click();
  await page.getByRole("menuitemradio", {name: "Manager"}).click();
  await page.getByRole("button", {name: "Approve", exact: true}).click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0]).toMatchObject({path: "workspace/cases/" + caseId + "/review", role: "manager", body: {action: "approve", version: 1}});
});

test("home has no accessibility violations", async ({page}, testInfo) => {
  await mockApi(page);
  await page.goto("/platform");
  await expect(page.locator(".hero-money strong")).toHaveText("$48,210");
  await expect(page.getByRole("heading", {name: /cases need you/})).toBeVisible();
  // Let the entrance animations finish so contrast is measured on the settled page.
  await page.waitForTimeout(2500);
  const accessibility = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  await testInfo.attach("axe", {body: JSON.stringify(accessibility.violations), contentType: "application/json"});
  expect(accessibility.violations.map(violation => violation.id + ": " + violation.nodes.map(node => node.target.join(" ")).join(" | "))).toEqual([]);
});
