const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function storage() {
  const values = new Map();
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  };
}

function browser(page, search, fetch) {
  const location = {
    origin: 'https://guide.example.test', hostname: 'guide.example.test', port: '',
    pathname: `/app/${page}.html`, search, assign(url) { this.redirect = url; },
  };
  const fields = {};
  const localStorage = storage();
  const sessionStorage = storage();
  const form = { dataset: { type: page }, addEventListener() {} };
  const buttons = ['google', 'facebook'].map(oauthProvider => ({
    dataset: { oauthProvider }, disabled: false,
    addEventListener(_event, callback) { this.click = callback; },
    querySelector() { return {}; },
  }));
  const window = { location, history: { replaceState() {} } };
  const context = vm.createContext({
    console, window, location, sessionStorage, localStorage, URL, URLSearchParams, fetch,
    $: () => form,
    document: {
      querySelectorAll: selector => selector === '[data-oauth-provider]' ? buttons : [],
      getElementById: id => fields[id] ??= {},
      querySelector: () => ({ classList: { add() {} } }),
      addEventListener(_event, callback) { this.ready = callback; },
    },
  });
  for (const name of ['config.js', 'api.js', 'auth.js']) {
    const source = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'js', name), 'utf8');
    vm.runInContext(source, context, { filename: name });
  }
  context.document.ready();
  return { location, buttons, localStorage, api: window.API, fields };
}

function response(value, status = 200) {
  return { ok: status < 300, status, json: async () => value };
}

test('login and registration buttons use the production origin and redirect to the matching provider', async () => {
  for (const page of ['login', 'register']) {
    for (const [i, provider, providerUrl] of [
      [0, 'google', 'https://accounts.google.com/o/oauth2/v2/auth'],
      [1, 'facebook', 'https://www.facebook.com/v24.0/dialog/oauth'],
    ]) {
      const { buttons, location } = browser(page, '', async (url, options) => {
        assert.equal(url, `https://guide.example.test/auth/${provider}/url`);
        assert.equal(options.credentials, 'include');
        return response({ auth_url: providerUrl });
      });
      await buttons[i].click();
      assert.equal(location.redirect, providerUrl);
    }
  }
});

test('a session can explicitly start Facebook linking', async () => {
  const { api, buttons, location } = browser('login', '?link=1', async (url, options) => {
    assert.equal(url, 'https://guide.example.test/auth/facebook/link');
    assert.equal(options.method, 'POST');
    assert.equal(options.credentials, 'include');
    return response({ auth_url: 'https://www.facebook.com/v24.0/dialog/oauth' });
  });
  api.sessionReady = Promise.resolve({ id: 1 });
  await buttons[1].click();
  assert.match(location.redirect, /^https:\/\/www\.facebook\.com\//);
});

test('callback session survives refresh and logout calls the backend before clearing local state', async () => {
  const calls = [];
  const { api, location, localStorage } = browser('index', '?auth=success&provider=google', async (url, options) => {
    calls.push([url, options.method, options.credentials, options.headers.Authorization]);
    if (url.endsWith('/auth/logout')) return response({}, 204);
    return response({ id: 7, username: 'OAuth User', email: 'oauth@example.com' });
  });
  localStorage.setItem('localguide_token', 'stale-bearer');

  assert.equal((await api.getProfile()).id, 7);
  assert.equal(calls[0][3], undefined);
  assert.equal(localStorage.getItem('localguide_token'), null);
  location.search = '';
  assert.equal((await api.getProfile()).id, 7);
  assert.equal(api.isLogged(), true);

  await api.logout();
  assert.equal(calls.at(-1)[0], 'https://guide.example.test/auth/logout');
  assert.deepEqual(calls.at(-1).slice(1, 3), ['POST', 'include']);
  assert.equal(api.isLogged(), false);
  assert.equal(location.href, 'login.html');
});
