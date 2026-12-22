// Loaded only by the isolated test identity process. No network mail delivery.
const original = global.fetch;
global.fetch = async (url, opts) => {
  if (String(url).startsWith('https://api.brevo.com/')) {
    const payload = JSON.parse(opts.body);
    process.send({
      email: payload.to[0].email,
      code: payload.textContent.match(/\d{6}/)[0],
    });
    return Response.json({});
  }
  return original(url, opts);
};

// Only this forked test process replaces Google's verifier.
const { OAuth2Client } = require('google-auth-library');
OAuth2Client.prototype.verifyIdToken = async function ({ idToken, audience }) {
  if (audience !== 'defect-test-client') throw Error('Unexpected audience');
  const fixtures = {
    'valid-new.test.signature': {
      sub: 'google-new',
      email: 'qa.google@gmail.com',
      name: 'Google QA',
      email_verified: true,
    },
    'valid-existing.test.signature': {
      sub: 'google-owner',
      email: 'a@defect.test',
      hd: 'defect.test',
      email_verified: true,
    },
    unverified: {
      sub: 'google-bad',
      email: 'qa.unverified@gmail.com',
      email_verified: false,
    },
    'foreign-existing.test.signature': {
      sub: 'google-foreign',
      email: 'a@defect.test',
      email_verified: true,
    },
  };
  if (!fixtures[idToken]) throw Error('Invalid signed token');
  return { getPayload: () => fixtures[idToken] };
};
