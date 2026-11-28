import {defineConfig} from '@playwright/test';
const port=process.env.TEST_PORT||'4173';
const baseURL='http://127.0.0.1:'+port;
export default defineConfig({
  testDir:'./tests/browser',
  workers:1,
  use:{baseURL,launchOptions:{executablePath:process.env.BROWSER_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'},headless:true},
  webServer:{command:'node scripts/serve.mjs',url:baseURL,env:{PORT:port},reuseExistingServer:!process.env.CI},
});
