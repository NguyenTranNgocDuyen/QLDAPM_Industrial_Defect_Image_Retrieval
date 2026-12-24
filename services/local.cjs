const { spawn } = require('node:child_process');
const demo = process.argv[2] === 'demo';
const run = (...args) => spawn(process.execPath, args, { stdio: 'inherit' });
const api = run('scripts.cjs', demo ? 'start-demo' : 'start');
const workers = run('workers.cjs');
async function ready() {
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 750));
    if (api.exitCode !== null) return;
    try {
      const res = await fetch('http://127.0.0.1:8080/api/health', {
        signal: AbortSignal.timeout(3500),
      });
      if (!res.ok) continue;
      const health = await res.json();
      if (![health.identity, health.store, health.inspection, health.phone, health.keyboard]
        .every((value) => value === true)) continue;
      if (demo) run('scripts.cjs', 'demo');
      console.log('Defect http://127.0.0.1:8080');
      return;
    } catch {}
  }
  console.error('Local services are still starting or unavailable. Check /api/health and the service logs.');
}
ready();
api.on('exit', (code) => {
  if (code) process.exitCode = code;
  workers.kill();
});
