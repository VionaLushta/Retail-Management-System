// Run from frontend with 8000, 5173 and 4173 free. No cookies or database access.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer, preview } from 'vite';

const api = 'http://127.0.0.1:8000';
const backend = spawn(process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python',
  ['-B','-c',`import sys,threading,uvicorn
from backend.main import app
server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8000,proxy_headers=False,access_log=False))
threading.Thread(target=lambda:(sys.stdin.read(),setattr(server,'should_exit',True)),daemon=True).start()
server.run()`],{cwd:'..', windowsHide:true,stdio:['pipe','inherit','inherit'],
    env:{...process.env,APP_ENV:'test',DB_ENV:'local',SMTP_ENABLED:'false',RETAIL_STREAM_READER_DSN:''}});
let dev, prod;
try {
  for (let i=0;i<100;i++) {
    assert.equal(backend.exitCode,null,'backend failed to start');
    if (await fetch(api+'/api/live').then(r=>r.ok,()=>false)) break;
    await delay(150);
  }
  const schema=await fetch(api+'/openapi.json').then(r=>r.json());
  assert.ok(schema.paths['/api/stream/analytics']);
  dev=await createServer({configLoader:'runner',optimizeDeps:{noDiscovery:true,include:[]}});
  await dev.listen();
  prod=await preview({configLoader:'runner'});
  for (const port of [8000,5173,4173]) {
    const response=await fetch('http://127.0.0.1:'+port+'/api/stream/analytics');
    assert.equal(response.status,401);
    console.log(port, 'PASS protected stream route',response.status);
  }
} finally {
  prod?.httpServer.close();
  await dev?.close();
  if (backend.exitCode===null) {
    const exit=once(backend,'exit');
    backend.stdin.end();
    await exit;
  }
}
