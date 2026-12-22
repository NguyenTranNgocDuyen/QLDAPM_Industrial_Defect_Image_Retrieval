const assert = require('node:assert/strict'),
  fs = require('node:fs');
const { password, emails } = require('../.local/demo.json');
async function run() {
  const base = 'http://127.0.0.1:8080';
  const post = async (path, data, token) =>
    fetch(base + path, {
      method: 'POST',
      headers: {
        ...(token ? { authorization: 'Bearer ' + token } : {}),
        ...(data instanceof FormData
          ? {}
          : { 'content-type': 'application/json' }),
      },
      body: data instanceof FormData ? data : JSON.stringify(data),
    });
  const { token } = await (
    await post('/api/auth/login', { email: emails[2], password })
  ).json();
  assert(token);
  try {
    for (const [kind, file] of [
      [
        'keyboard-inspections',
        process.argv[2] ||
          '../datasets/keyboard/derived/key-swap-pilot/images/001_original.png',
      ],
      ['detections', process.argv[3] || '../image-processing/data/123k.jpeg'],
    ]) {
      const data = new FormData();
      data.append(
        'image',
        new Blob([fs.readFileSync(file)]),
        file.split('/').pop(),
      );
      data.append('surface', 'front');
      data.append(
        'deviceInfo',
        kind === 'detections' ? 'Điện thoại mẫu' : 'Bàn phím mẫu',
      );
      const r = await post('/api/' + kind, data, token);
      const x = await r.json();
      console.log(
        kind,
        r.status,
        x.status,
        x.message,
        x.keyboard?.keysDetected,
        x.localization?.source,
        x.damage?.status,
        x.summary?.reasons,
      );
      assert.equal(r.status, 200);
      const image = await fetch(base + x.displayImage.url, {
        headers: { authorization: 'Bearer ' + token },
      });
      assert.equal(image.status, 200);
      console.log('image bytes', (await image.arrayBuffer()).byteLength);
    }
  } finally {
    await post('/api/auth/logout', {}, token);
  }
}
run();
