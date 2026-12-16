// Exercise the actual update settings handlers without opening an app or reaching a network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const { setImmediate: nextTurn } = require('node:timers/promises');

const source = fs.readFileSync(path.resolve(__dirname, '../../web/app.js'), 'utf8');
const start = source.indexOf('const DESKTOP_CLIENT=');
const end = source.indexOf('api("/api/settings")', start);
assert.ok(start >= 0 && end > start);
const section = source.slice(start, end);
const ownUrl = 'https://github.com/MS0081/ACE-Music-V1-Flash/releases/tag/v1.0.0';

async function page(initial, { desktop = false, reply = initial } = {}) {
  const elements = new Map();
  const calls = [], navigation = [];
  const element = id => {
    if (!elements.has(id)) elements.set(id, { hidden: true, addEventListener() {} });
    return elements.get(id);
  };
  const ctx = vm.createContext({
    api: async (url, data) => {
      calls.push([url, data]);
      return { json: async () => data ? reply : initial };
    },
    $: element, t: key => key, serverText: String, stored: () => null, store() {},
    location: { search: desktop ? '?client=desktop' : '', assign: url => navigation.push(url) },
    URLSearchParams,
  });
  vm.runInContext(section, ctx);
  await nextTurn();
  return { element, calls, navigation };
}

test('unconfigured channel blocks stale opt-ins, notices and manual requests', async () => {
  const p = await page({ configured: false, auto: true, auto_download: true, available: true, latest: '99.0.0', url: 'https://github.com/ACE-Music/ACE-Music-V1-Flash' });
  assert.equal(p.element('update-auto').checked, false);
  assert.equal(p.element('update-auto').disabled, true);
  assert.equal(p.element('update-download').checked, false);
  assert.equal(p.element('update-download').disabled, true);
  assert.equal(p.element('update-check').disabled, true);
  assert.equal(p.element('update-status').textContent, 'settings.updates.not_configured');
  assert.equal(p.element('app-update').hidden, true);
  await p.element('update-check').onclick();
  await p.element('update-auto').onchange({ target: { checked: true } });
  await p.element('update-download').onchange({ target: { checked: true } });
  assert.equal(p.calls.length, 1);
});

test('an older or unrelated desktop service with no channel flag is closed', async () => {
  const p = await page({ auto: true, auto_download: true, available: true }, { desktop: true });
  await p.element('update-check').onclick();
  assert.equal(p.element('update-check').disabled, true);
  assert.equal(p.navigation.length, 0);
  assert.equal(p.calls.length, 1);
});

test('configured browser channel retains the manual check and own release link', async () => {
  const p = await page({ configured: true, auto: false }, { reply: { configured: true, checked: true, available: true, latest: '1.0.0', url: ownUrl } });
  assert.equal(p.element('update-check').disabled, false);
  assert.equal(p.calls.length, 1);
  await p.element('update-check').onclick();
  assert.equal(p.calls.length, 2);
  assert.equal(p.calls[1][1].check, true);
  assert.equal(p.element('app-update-go').href, ownUrl);
  assert.equal(p.element('app-update').hidden, false);
});

test('a check returning an unconfigured channel leaves the controls disabled', async () => {
  const p = await page({ configured: true, auto: false }, { reply: { configured: false, checked: true, available: false } });
  await p.element('update-check').onclick();
  assert.equal(p.element('update-check').disabled, true);
});
