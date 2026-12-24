const fs = require('node:fs'),
  { randomBytes } = require('node:crypto'),
  { spawn } = require('node:child_process');
const secret = () => randomBytes(32).toString('hex');
const services = ['identity', 'store', 'inspection', 'gateway'];
const command = process.argv[2];
if (command === 'setup') {
  const config = [
    'INTERNAL_KEY=' + secret(),
    'OTP_KEY=' + secret(),
    'DEFECT_WORKER_KEY=' + secret(),
    'ADMIN_EMAIL=',
    'BREVO_MAIL_API_KEY=',
    'BREVO_SENDER_EMAIL=',
    'GOOGLE_SERVER_CLIENT_ID=',
  ];
  for (const name of services.slice(0, 3))
    config.push(name.toUpperCase() + '_PASSWORD=' + secret());
  fs.writeFileSync('.env', config.join('\n') + '\n', {
    flag: 'wx',
    mode: 0o600,
  });
} else {
  process.loadEnvFile('.env');
  if (command === 'start-demo' || command === 'demo') {
    if (
      process.env.ADMIN_EMAIL &&
      process.env.ADMIN_EMAIL !== 'admin@a.test'
    )
      throw Error('Demo is disabled for real deployments');
    process.env.ADMIN_EMAIL = 'admin@a.test';
  }
  if (command === 'start' || command === 'start-demo') {
    const children = services.map((name) => {
      const env = { ...process.env };
      delete env.GEMINI_API_KEY;
      delete env.GEMINI_MODEL;
      if (name !== 'store') delete env.KNOWLEDGE_GEMINI_API_KEY;
      for (const n of services)
        if (n !== name) delete env[n.toUpperCase() + '_PASSWORD'];
      if (name !== 'identity')
        for (const key of [
          'OTP_KEY',
          'OTP_REDIS_URL',
          'OTP_REDIS_PREFIX',
          'BREVO_MAIL_API_KEY',
          'BREVO_SENDER_EMAIL',
        ])
          delete env[key];
      if (name !== 'inspection') delete env.DEFECT_WORKER_KEY;
      if (name !== 'inspection')
        for (const key of ['FCM_ENABLED', 'FCM_PROJECT_ID', 'GOOGLE_APPLICATION_CREDENTIALS'])
          delete env[key];
      return spawn(process.execPath, ['dist/main.js', name], {
        stdio: 'inherit',
        env,
      });
    });
    const stop = () => children.forEach((p) => p.kill());
    for (const child of children)
      child.once('exit', (code) => {
        if (code) process.exitCode = code;
        stop();
      });
    process.on('SIGINT', stop);
    process.on('SIGTERM', stop);
  } else if (command === 'demo') require('./test/demo.cjs');
}
