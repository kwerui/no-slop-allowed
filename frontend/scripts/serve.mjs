import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const child=spawn(process.env.PYTHON||'python',['-B',fileURLToPath(new URL('./editor_server.py',import.meta.url))],{stdio:'inherit',env:process.env,windowsHide:true});
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>child.kill());
child.on('exit',code=>process.exit(code??1));
