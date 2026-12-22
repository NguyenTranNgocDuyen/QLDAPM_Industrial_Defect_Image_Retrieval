const { spawn } = require('node:child_process');
const { resolve, delimiter } = require('node:path');
const { parseEnv } = require('node:util');
const fs = require('node:fs');
const config = parseEnv(fs.readFileSync('.env', 'utf8'));
if (!config.DEFECT_WORKER_KEY) throw Error('Missing DEFECT_WORKER_KEY in .env');
const env = {
  ...process.env,
  DEFECT_WORKER_KEY: config.DEFECT_WORKER_KEY,
  KEYBOARD_QUAD_PROFILE: process.env.KEYBOARD_QUAD_PROFILE || 'runtime',
  YOLO_CONFIG_DIR: resolve('.local'),
};
delete env.GEMINI_API_KEY;
delete env.GEMINI_MODEL;
if (fs.existsSync('.local/yolo'))
  env.PYTHONPATH = [resolve('.local/yolo'), env.PYTHONPATH]
    .filter(Boolean)
    .join(delimiter);
const python = process.argv[2] || process.env.DEFECT_PYTHON || 'python';
for (const name of [
  'defect_vision.damage_api',
  'keyboard_vision.keyboard_api',
]) {
  const child = spawn(python, ['-m', name], {
    cwd: resolve('../image-processing'),
    env:
      name === 'keyboard_vision.keyboard_api'
        ? {
            ...env,
            GEMINI_API_KEY:
              process.env.GEMINI_API_KEY || config.GEMINI_API_KEY || '',
            GEMINI_MODEL: process.env.GEMINI_MODEL || config.GEMINI_MODEL || '',
          }
        : env,
    stdio: 'inherit',
  });
  child.on('exit', (code) => {
    if (code) console.error(name, 'stopped', code);
  });
  process.on('SIGINT', () => child.kill());
  process.on('SIGTERM', () => child.kill());
}
