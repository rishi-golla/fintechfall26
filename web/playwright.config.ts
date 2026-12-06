import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir:"./tests", workers:1, timeout:60000,
  use:{baseURL:"http://127.0.0.1:3000",viewport:{width:1440,height:980},
    launchOptions:{executablePath:process.env.CHROMIUM_PATH,args:process.env.CLAIMFORGE_BROWSER_SINGLE_PROCESS ? ["--no-zygote","--single-process"] : []},trace:"retain-on-failure"},
  webServer:{
    command:"python tests/services.py",url:"http://127.0.0.1:3000",timeout:120000,
  },
});
