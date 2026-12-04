import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test("queue filters and sorts the 50,000-claim database", async ({page})=>{
  await page.goto("/");
  await expect(page.getByRole("heading",{name:"Find what your lab is owed."})).toBeVisible();
  await page.getByRole("link",{name:"Open workspace"}).click();
  await expect(page).toHaveURL("/platform");
  await expect(page.getByText("50,000",{exact:true})).toBeVisible();
  await page.getByRole("link",{name:"Open claims queue"}).click();
  const payers=page.getByLabel("Payer",{exact:true});
  const sort=page.getByLabel("Sort by");
  await expect(page.getByRole("row").nth(1)).toBeVisible();
  const samples:number[]=[];
  for(let i=0;i<24;i++){
    const sortKey=i%2?"priority":"risk";
    const payer=i%2?"pacific-shield":"golden-state";
    const currentPayer=i===0?"":i%2?"golden-state":"pacific-shield";
    const start=performance.now();
    const sorted=page.waitForResponse(r=>{const u=new URL(r.url()); return u.pathname==="/api/cases" && u.searchParams.get("sort")===sortKey && (u.searchParams.get("payer")??"")===currentPayer;});
    // Each sample measures a changed filter/sort result through browser rendering.
    await sort.selectOption(sortKey);
    await sorted;
    const filtered=page.waitForResponse(r=>{const u=new URL(r.url()); return u.pathname==="/api/cases" && u.searchParams.get("sort")===sortKey && u.searchParams.get("payer")===payer;});
    await payers.selectOption(payer);
    await filtered;
    await expect(page.getByRole("row").nth(1)).toContainText(i%2?"Pacific Shield":"Golden State Health Plan");
    samples.push(performance.now()-start);
  }
  const p95=samples.sort((a,b)=>a-b)[Math.ceil(samples.length*.95)-1];
  console.log("50k queue filter + sort browser p95: "+p95.toFixed(1)+" ms");
  expect(p95).toBeLessThan(300);
  await page.getByRole("button",{name:"Next"}).click();
  await expect(page.getByText("Page 2",{exact:true})).toBeVisible();
  await page.getByLabel("Payer",{exact:true}).selectOption("");
  await page.getByText("More filters",{exact:true}).click();
  await page.getByLabel("CPT",{exact:true}).fill("81479");
  await page.getByLabel("CARC",{exact:true}).fill("197");
  await page.getByLabel("Minimum at risk ($)").fill("5000");
  await page.getByRole("button",{name:"Apply filters"}).click();
  await expect(page.getByRole("row").nth(1)).toContainText("CASE-0042");
  await expect(page.getByRole("row")).toHaveCount(2);
});

test("hero evidence and independent approval update in an open browser", async ({page,browser}, testInfo)=>{
  const capture=async (name:string)=>{if(process.env.CLAIMFORGE_CAPTURE) await page.screenshot({path:"captures/"+name+".png"});};
  await page.goto("/");
  await expect(page.getByRole("heading",{name:"Find what your lab is owed."})).toBeVisible();
  await page.getByRole("link",{name:"Open workspace"}).click();
  await expect(page).toHaveURL("/platform");
  await expect(page.getByText("50,000",{exact:true})).toBeVisible();
  await capture("01-overview");
  await page.getByRole("link",{name:"Open claims queue"}).click();
  await expect(page.getByRole("row").nth(1)).toBeVisible();
  await capture("02-queue");
  await page.getByRole("link",{name:"Open demo case"}).click();
  await page.getByRole("button",{name:/Authorization letter/}).click();
  await expect(page.getByText(/Effective on date of service/)).toBeVisible();
  await expect(page.getByText("$38.12",{exact:true})).toBeVisible();
  await capture("03-evidence");
  const accessibility=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa"]).analyze();
  await testInfo.attach("axe", {body:JSON.stringify(accessibility.violations),contentType:"application/json"});
  expect(accessibility.violations).toEqual([]);
  await page.getByRole("link",{name:"Open review"}).click();
  await expect(page.getByText("Live updates",{exact:true})).toBeVisible();
  await page.evaluate(()=>document.body.dataset.demoMarker="same-page");
  await page.getByRole("button",{name:"Approve as analyst"}).click();
  await expect(page.getByText("Needs manager",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Submit to simulated payer"})).toHaveCount(0);
  await capture("04-manager-required");
  const manager=await browser.newPage({baseURL:"http://127.0.0.1:3000"});
  try{
    await manager.goto("/review");
    await manager.getByLabel("Demo role").selectOption("manager");
    await manager.getByRole("button",{name:"Approve as manager"}).click();
    await expect(page.getByRole("button",{name:"Submit to simulated payer"})).toBeVisible({timeout:10000});
    await page.getByRole("button",{name:"Submit to simulated payer"}).click();
    await expect(page.getByText("Payer overturned the denial")).toBeVisible();
    await expect(page.getByText("$5,458.12 recovered in simulation",{exact:true})).toBeVisible();
    await expect(page.locator("body")).toHaveAttribute("data-demo-marker","same-page");
    await capture("05-payer-result");
    await page.getByRole("link",{name:"Audit trail"}).click();
    await expect(page.getByText("CASE-0042 decisions")).toBeVisible();
    await expect(page.getByText("manager",{exact:true})).toBeVisible();
    await capture("06-audit");
  } finally {await manager.close();}
});
