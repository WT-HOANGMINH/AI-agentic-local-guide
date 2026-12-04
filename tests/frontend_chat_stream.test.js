const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..');

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.className = '';
    this.textContent = '';
    this.innerHTML = '';
    this.parentNode = null;
    this.scrollHeight = 0;
    this.scrollTop = 0;
    this.clientHeight = 0;
    this.classList = {
      add: (...names) => {
        const values = new Set(this.className.split(/\s+/).filter(Boolean));
        names.forEach(name => values.add(name));
        this.className = [...values].join(' ');
      },
      remove: (...names) => {
        const values = new Set(this.className.split(/\s+/).filter(Boolean));
        names.forEach(name => values.delete(name));
        this.className = [...values].join(' ');
      },
      toggle: (name, force) => {
        const values = new Set(this.className.split(/\s+/).filter(Boolean));
        const shouldAdd = force === undefined ? !values.has(name) : force;
        if (shouldAdd) values.add(name);
        else values.delete(name);
        this.className = [...values].join(' ');
        return shouldAdd;
      },
      contains: name => this.className.split(/\s+/).includes(name),
    };
  }

  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    return child;
  }

  append(...children) {
    children.forEach(child => this.appendChild(child));
  }

  replaceWith(replacement) {
    if (!this.parentNode) return;
    const siblings = this.parentNode.children;
    const index = siblings.indexOf(this);
    if (index >= 0) {
      replacement.parentNode = this.parentNode;
      siblings.splice(index, 1, replacement);
    }
    this.parentNode = null;
  }

  remove() {
    if (!this.parentNode) return;
    const siblings = this.parentNode.children;
    const index = siblings.indexOf(this);
    if (index >= 0) siblings.splice(index, 1);
    this.parentNode = null;
  }

  querySelectorAll() {
    return [];
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
  }

  addEventListener() {}
  focus() {}
}

function responseFor(events, readError) {
  const frames = events.map(event =>
    `data: ${JSON.stringify(event)}\n\n`
  );
  const chunks = frames.map(frame => new TextEncoder().encode(frame));
  let index = 0;
  return {
    ok: true,
    body: {
      getReader: () => ({
        async read() {
          if (index < chunks.length) return { value: chunks[index++], done: false };
          if (readError) throw readError;
          return { value: undefined, done: true };
        },
        releaseLock() {},
      }),
    },
  };
}

function loadChatStream(events, readError) {
  const box = new FakeElement('div');
  const input = new FakeElement('input');
  input.value = '';
  const send = new FakeElement('button');
  send.innerHTML = 'Send';
  const nodes = {
    '#messages': box,
    '#input': input,
    '#send': send,
  };
  const context = {
    window: { LOCAL_GUIDE_CONFIG: {} },
    document: {
      querySelector: selector => nodes[selector],
      createElement: tagName => new FakeElement(tagName),
      dispatchEvent() {},
    },
    location: { hostname: 'localhost' },
    localStorage: { getItem: () => null },
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async () => responseFor(events, readError),
    TextDecoder,
    TextEncoder,
    AbortController,
    DOMException,
    CustomEvent: class {},
    Intl,
    console: { warn() {}, error() {} },
    setTimeout,
    clearTimeout,
  };
  vm.runInNewContext(
    fs.readFileSync(path.join(root, 'frontend', 'js', 'chat-stream.js'), 'utf8'),
    context
  );
  context.window.DGChat.init({
    messages: '#messages',
    input: '#input',
    send: '#send',
    replaceExisting: false,
  });
  return { chat: context.window.DGChat, box };
}

function loadApiChatStream(events, readError) {
  const warnings = [];
  const context = {
    window: { LOCAL_GUIDE_CONFIG: {} },
    localStorage: { getItem: () => null },
    sessionStorage: { getItem: () => null, setItem() {} },
    fetch: async () => responseFor(events, readError),
    TextDecoder,
    TextEncoder,
    Intl,
    console: { warn: (...args) => warnings.push(args) },
  };
  vm.runInNewContext(
    fs.readFileSync(path.join(root, 'frontend', 'js', 'ai-chat.js'), 'utf8'),
    context
  );
  return { api: context.window.API, warnings };
}

test('chat widget renders a successful result without a connection error', async () => {
  const { chat, box } = loadChatStream([
    { type: 'result', text: 'Weather forecast', links: [], suggestions: [] },
    { type: 'done' },
  ]);

  await chat.send('weather');

  assert.equal(box.children.some(child => child.classList.contains('dg-error')), false);
  assert.equal(box.children.some(child => child.innerHTML.includes('Weather forecast')), true);
});

test('chat widget shows a connection error when the stream drops before result', async () => {
  const { chat, box } = loadChatStream([
    { type: 'token', text: 'Partial answer' },
  ], new TypeError('network disconnected'));

  await chat.send('weather');

  assert.equal(box.children.some(child => child.classList.contains('dg-error')), true);
});

test('chat widget does not label post-result rendering or disconnect issues as connection errors', async () => {
  const { chat, box } = loadChatStream([
    { type: 'result', text: 'Weather forecast', links: [null], suggestions: [] },
  ], new TypeError('network disconnected'));

  await chat.send('weather');

  assert.equal(box.children.some(child => child.classList.contains('dg-error')), false);
  assert.equal(box.children.some(child => child.innerHTML.includes('Weather forecast')), true);
});

test('shared chat stream ignores callback failures after receiving result', async () => {
  const { api, warnings } = loadApiChatStream([
    { type: 'result', text: 'Weather forecast' },
  ], new TypeError('network disconnected'));

  await api.chatStream('weather', {
    onResult() {
      throw new Error('result decoration failed');
    },
  });

  assert.equal(warnings.length, 1);
});

test('shared chat stream propagates disconnects before result', async () => {
  const { api } = loadApiChatStream([
    { type: 'token', text: 'Partial answer' },
  ], new TypeError('network disconnected'));

  await assert.rejects(
    api.chatStream('weather'),
    /network disconnected/
  );
});
