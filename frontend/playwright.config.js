import {defineConfig} from '@playwright/test';
const port=process.env.TEST_PORT||'4173';
const baseURL='http://127.0.0.1:'+port;
const backendPort=process.env.BACKEND_TEST_PORT||'4191';
if(!/^\d+$/.test(backendPort)||Number(backendPort)<1024||Number(backendPort)>65535)throw new Error('Invalid isolated Backend test port');
process.env.BACKEND_TEST_PORT=backendPort;
export default defineConfig({
  testDir:'./tests/browser',
  workers:1,
  use:{baseURL,launchOptions:{executablePath:process.env.BROWSER_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'},headless:true},
  webServer:{command:'node scripts/serve.mjs',url:baseURL,
    env:{PORT:port,UNFLAT_BACKEND_URL:'http://127.0.0.1:'+backendPort,UNFLAT_BACKEND_TOKEN:'b'.repeat(32)},
    reuseExistingServer:false},
});
