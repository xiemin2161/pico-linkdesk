'use strict';
const buttons = Object.fromEntries(['shoot', 'record', 'retry', 'close'].map(id => [id, document.getElementById(id)]));
for (const [id, button] of Object.entries(buttons)) {
  button.addEventListener('click', () => window.linkDeskCast.action(id));
}
window.linkDeskCast.observe(state => {
  buttons.shoot.textContent = state.shooting ? '截图中…' : '截图';
  buttons.shoot.disabled = !state.videoLive || state.shooting;
  buttons.record.textContent = state.stopping ? '保存中…' : state.recording ? '停止录制' : '开始录制';
  buttons.retry.disabled = !state.retry;
  buttons.record.disabled = state.stopping || (!state.recording && !state.videoLive);
});
