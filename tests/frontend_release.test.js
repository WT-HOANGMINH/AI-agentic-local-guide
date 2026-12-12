const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const frontend = path.join(__dirname, "..", "frontend");
const configScript = fs.readFileSync(path.join(frontend, "js", "config.js"), "utf8");

function loadConfig(origin, overrides = {}) {
  const window = { location: new URL(origin), ...overrides };
  vm.runInNewContext(configScript, { window });
  assert.equal(window.LOCAL_GUIDE_CONFIG.API_BASE, window.API_BASE_URL);
  return window.API_BASE_URL;
}

test("Render frontend uses its own HTTPS origin by default", () => {
  assert.equal(
    loadConfig("https://danang-guide.onrender.com"),
    "https://danang-guide.onrender.com"
  );
});

test("a separate frontend can explicitly select its reviewed HTTPS API", () => {
  assert.equal(
    loadConfig("https://guide.example.test", {
      LOCAL_GUIDE_API_BASE: "https://api.example.test/",
    }),
    "https://api.example.test"
  );
});

test("a local static frontend still calls the local FastAPI port", () => {
  assert.equal(loadConfig("http://localhost:5500"), "http://localhost:8000");
  assert.equal(loadConfig("http://127.0.0.1:8000"), "http://127.0.0.1:8000");
});

for (const page of ["login.html", "register.html"]) {
  test(`${page} offers password, Google, and Facebook sign-in`, () => {
    const markup = fs.readFileSync(path.join(frontend, page), "utf8");
    assert.match(markup, /<form\b/i);
    assert.match(markup, /type=["']password["']/i);
    assert.match(markup, /data-oauth-provider="google"/);
    assert.match(markup, /data-oauth-provider="facebook"/);
    assert.doesNotMatch(markup, /Đăng nhập qua Google và Facebook tạm ngừng/);
  });
}
