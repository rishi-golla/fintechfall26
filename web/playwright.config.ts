import { defineConfig } from "@playwright/test";
// The specs stub the API, so only the built Next server is needed (run "npm run build" first).
const port = process.env.CLAIMFORGE_WEB_PORT ?? "3000";
export default defineConfig({
  testDir:"./tests", workers:1, timeout:60000,
  use:{baseURL:"http://127.0.0.1:"+port,viewport:{width:1440,height:980},
    launchOptions:{executablePath:process.env.CHROMIUM_PATH,args:process.env.CLAIMFORGE_BROWSER_SINGLE_PROCESS ? ["--no-zygote","--single-process"] : []},trace:"retain-on-failure"},
  webServer:{
    command:"npx next start -H 127.0.0.1 -p "+port,url:"http://127.0.0.1:"+port,timeout:120000,
  },
});
