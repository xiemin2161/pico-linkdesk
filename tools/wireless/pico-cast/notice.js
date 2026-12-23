'use strict';
const notice = document.getElementById('notice');
window.linkDeskCast.observe(state => {
  notice.textContent = state.notice || '';
  notice.classList.toggle('error', state.failed === true);
});
