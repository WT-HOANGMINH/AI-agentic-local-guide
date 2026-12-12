const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const frontend = path.join(__dirname, '..', 'frontend', 'js');
const origin = 'https://danang-guide.onrender.com';
const googleUrl = 'https://accounts.google.com/o/oauth2/v2/auth';
const facebookUrl = 'https://www.facebook.com/v24.0/dialog/oauth';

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
    origin, hostname: 'danang-guide.onrender.com', port: '',
    pathname: `/app/${page}.html`, search, hash: '',
    assign(url) { this.redirect = url; },
    replace(url) { this.redirect = url; },
  };
  const fields = {};
  const localStorage = storage();
  const form = {
    dataset: { type: page },
    addEventListener(event, callback) { this[event] = callback; },
    querySelector() { return {}; },
  };
  const buttons = ['google', 'facebook'].map(oauthProvider => ({
    dataset: { oauthProvider },
    disabled: false,
    label: {},
    addEventListener(_event, callback) { this.click = callback; },
    querySelector() { return this.label; },
  }));
  const notices = [];
  const ready = [];
  const window = { location, history: { replaceState() {} } };
  const context = vm.createContext({
    window, location, URL, URLSearchParams, fetch, atob, localStorage,
    sessionStorage: storage(),
    $: selector => selector === '#auth-form' ? form : fields[selector.slice(1)],
    document: {
      querySelectorAll: selector => selector === '[data-oauth-provider]' ? buttons : [],
      getElementById: id => fields[id] ??= {},
      querySelector: () => ({ classList: { add() {} }, prepend: item => notices.push(item) }),
      createElement: () => ({ setAttribute() {} }),
      addEventListener(_event, callback) { ready.push(callback); },
    },
  });
  for (const name of ['config.js', 'api.js', page === 'index' ? 'oauth-ui.js' : 'auth.js']) {
    const source = fs.readFileSync(path.join(frontend, name), 'utf8');
    vm.runInContext(source, context, { filename: name });
  }
  const start = () => Promise.all(ready.map(callback => callback()));
  if (page !== 'index') start();
  return { location, buttons, localStorage, api: window.API, fields, form, notices, start, context };
}

function response(value, status = 200) {
  return { ok: status < 300, status, json: async () => value };
}

test('login and registration start Google and Facebook code flows on the deployed origin', async () => {
  for (const page of ['login', 'register']) {
    for (const [index, provider, providerUrl] of [
      [0, 'google', googleUrl],
      [1, 'facebook', facebookUrl],
    ]) {
      const { buttons, location } = browser(page, '', async (url, options) => {
        assert.equal(url, `${origin}/auth/${provider}/url`);
        assert.equal(options.method, 'GET');
        assert.equal(options.credentials, 'include');
        return response({ auth_url: providerUrl });
      });
      await buttons[index].click();
      assert.equal(location.redirect, providerUrl);
    }
  }
});

test('front end rejects OAuth URLs from any other origin', async () => {
  const { buttons, fields, location } = browser('login', '', async () =>
    response({ auth_url: 'https://lookalike.example.test/oauth' }));
  await buttons[0].click();
  assert.equal(location.redirect, undefined);
  assert.match(fields.message.textContent, /không hợp lệ/);
  assert.ok(buttons.every(button => !button.disabled));
});

test('linking only sends POST after an existing local account session is verified', async () => {
  const calls = [];
  const { api, buttons, location } = browser('login', '?link=1', async (url, options) => {
    calls.push([url, options.method, options.credentials]);
    return response({ auth_url: facebookUrl });
  });
  assert.equal(buttons[1].label.textContent, 'Liên kết Facebook');
  api.sessionReady = Promise.resolve(null);
  await buttons[1].click();
  assert.equal(location.redirect, 'login.html?auth=error&result=sign_in_required&provider=facebook');
  assert.deepEqual(calls, []);

  api.sessionReady = Promise.resolve({ id: 1 });
  await buttons[1].click();
  assert.equal(location.redirect, facebookUrl);
  assert.deepEqual(calls, [[`${origin}/auth/facebook/link`, 'POST', 'include']]);
});

test('a matching email requires password sign-in and an explicit link click', async () => {
  const calls = [];
  const { fields, form, location } = browser(
    'login', '?auth=error&provider=google&result=link_required', async (url, options) => {
      calls.push([url, options.method]);
      return response({ user_id: 4, access_token: 'test-token' });
    });
  assert.match(fields.message.textContent, /Email từ Google đã thuộc/);
  fields.email = { value: 'existing@example.test' };
  fields.password = { value: 'test-password' };
  await form.submit({ preventDefault() {} });
  assert.equal(location.href, 'login.html?link=1&provider=google');
  assert.deepEqual(calls, [[`${origin}/auth/login`, 'POST']]);
});

test('Facebook missing email guides the user to password signup or linking', () => {
  const { fields } = browser('login', '?auth=error&provider=facebook&result=email_required');
  assert.match(fields.message.textContent, /Facebook không cung cấp email/);
  assert.match(fields.message.textContent, /liên kết Facebook với tài khoản DaNangGuide hiện có/);
});

test('a verified cookie session takes precedence over an older local bearer and can log out', async () => {
  const calls = [];
  const { api, localStorage, location, notices, start } = browser(
    'index', '?auth=success&provider=google', async (url, options) => {
      calls.push([url, options.method, options.credentials, options.headers.Authorization]);
      if (url.endsWith('/auth/logout')) return response({}, 204);
      return response({ id: 7, username: 'OAuth User', email: 'new@example.test' });
    });
  localStorage.setItem('localguide_token', 'stale-bearer');
  await start();
  assert.deepEqual(calls[0], [`${origin}/auth/me`, 'GET', 'include', undefined]);
  assert.match(notices[0].textContent, /Đăng nhập Google thành công/);
  assert.equal(localStorage.getItem('localguide_token'), null);
  assert.equal((await api.getProfile()).id, 7);
  assert.equal(api.isLogged(), true);

  await api.logout();
  assert.deepEqual(calls.at(-1), [`${origin}/auth/logout`, 'POST', 'include', undefined]);
  assert.equal(api.isLogged(), false);
  assert.equal(location.href, 'login.html');
});

test('a callback query alone cannot discard a valid legacy bearer or claim a successful link', async () => {
  const headers = [];
  const oldToken = 'e30.e30.legacy';
  const { api, localStorage, notices, start } = browser(
    'index', '?auth=success&result=linked&provider=google', async (_url, options) => {
      headers.push(options.headers.Authorization);
      return options.headers.Authorization
        ? response({ id: 4, username: 'Password User', email: 'existing@example.test' })
        : response({ error: 'Unauthorized' }, 401);
    });
  localStorage.setItem('localguide_token', oldToken);
  await start();
  assert.deepEqual(headers, [undefined, `Bearer ${oldToken}`]);
  assert.equal(localStorage.getItem('localguide_token'), oldToken);
  assert.equal(api.isLogged(), true);
  assert.match(notices[0].textContent, /Chưa thể xác minh phiên đăng nhập/);
});

test('Facebook users without email keep itinerary browser state scoped to their account id', async () => {
  const { api, context } = browser('index', '', async () =>
    response({ id: 12, username: 'Facebook User', email: null }));
  assert.equal((await api.getProfile()).email, null);
  assert.equal(vm.runInContext('itineraryIdKey()', context), 'lg_itinerary_server_id_user:12');
});
