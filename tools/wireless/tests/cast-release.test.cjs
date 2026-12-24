const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');

function page() {
  const clicks = [];
  const video = {
    readyState: 4, getClientRects: () => [1],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }),
    dispatchEvent(event) {
      if (event.type === 'mousemove' && ++document.moves === 2) document.labels = ['结束投屏'];
    }
  };
  const document = {
    body: { innerText: '' }, labels: [], moves: 0, video,
    querySelector: () => document.video, elementFromPoint: () => video,
    querySelectorAll: () => document.labels.map(innerText => ({
      innerText, getAttribute: () => null, getClientRects: () => [1],
      click: () => clicks.push(innerText)
    }))
  };
  const source = readFileSync(join(__dirname, '../pico-cast/release-session.js'), 'utf8');
  const step = runInNewContext(source, {
    document, window: {}, performance, getComputedStyle: () => ({ visibility: 'visible' }),
    MouseEvent: class { constructor(type) { this.type = type; } }
  });
  return { document, step, clicks };
}

test('reveal controls again but never repeat end or confirmation', () => {
  const { document, step, clicks } = page();
  let phase = 'control';
  for (let i = 0; i < 5; i++) phase = step(phase);
  assert.equal(phase, 'dialog');
  document.labels = ['结束'];
  assert.equal(step(phase), 'dialog');
  document.body.innerText = '结束投屏？';
  for (let i = 0; i < 30; i++) phase = step(phase);
  assert.equal(phase, 'receipt');
  assert.deepEqual(clicks, ['结束投屏', '结束']);
  document.labels = ['建立投屏'];
  assert.equal(step(phase), 'receipt');
  document.video = null;
  assert.equal(step(phase), 'confirmed');
});

test('missing player or ambiguous end control cannot prove release', () => {
  const { document, step, clicks } = page();
  document.video = null;
  assert.equal(step('receipt'), 'receipt');
  document.labels = ['结束投屏', '结束投屏'];
  assert.equal(step('control'), 'control');
  assert.deepEqual(clicks, []);
});
