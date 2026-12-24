(phase => {
  function button(label) {
    const matches = Array.from(document.querySelectorAll('button,[role="button"]')).filter(element =>
      (element.innerText || element.textContent).trim() === label && !element.disabled &&
      element.getAttribute('aria-disabled') !== 'true' && element.getClientRects().length &&
      getComputedStyle(element).visibility === 'visible');
    return matches.length === 1 ? matches[0] : null;
  }

  const video = document.querySelector('video');
  const playing = video && !video.ended && !video.paused && video.readyState >= 2 &&
    video.getClientRects().length && getComputedStyle(video).visibility === 'visible';
  if (button('建立投屏') && !playing) return 'confirmed';
  if (phase === 'receipt') return phase;

  const dialog = /结束投屏[？?]/.test(document.body?.innerText ?? '');
  if (phase === 'dialog') {
    const confirm = dialog && button('结束');
    if (!confirm) return phase;
    confirm.click();
    return 'receipt';
  }

  const end = button('结束投屏');
  if (end && !dialog) {
    end.click();
    return 'dialog';
  }
  if (video && !dialog) {
    // PICO hides the controls again when the pointer stops moving.
    const rect = video.getBoundingClientRect();
    const x = Math.floor(rect.left + rect.width / 2) + (Math.floor(performance.now() / 100) % 2);
    const y = Math.floor(rect.top + rect.height / 2);
    const target = document.elementFromPoint(x, y) || video;
    const pointer = { bubbles: true, clientX: x, clientY: y, view: window };
    target.dispatchEvent(new MouseEvent('mouseover', pointer));
    target.dispatchEvent(new MouseEvent('mousemove', pointer));
  }
  return phase;
})
