(async () => {
  function button(label) {
    return Array.from(document.querySelectorAll('button,[role="button"]')).find(element =>
      (element.innerText || element.textContent).trim() === label && !element.disabled &&
      element.getAttribute('aria-disabled') !== 'true' && element.getClientRects().length &&
      getComputedStyle(element).visibility === 'visible');
  }

  if (button('建立投屏')) return true;
  if (!document.querySelector('video')) return false;

  // PICO only shows the end control when the pointer moves over the playback area.
  const x = Math.floor(innerWidth / 2);
  const y = Math.floor(innerHeight / 2);
  const target = document.elementFromPoint(x, y);
  const pointer = { bubbles: true, clientX: x, clientY: y, view: window };
  target?.dispatchEvent(new MouseEvent('mouseover', pointer));
  target?.dispatchEvent(new MouseEvent('mousemove', pointer));

  const deadline = performance.now() + 1800;
  let opened = false;
  let confirmed = false;
  while (performance.now() < deadline) {
    if (button('建立投屏')) return true;
    const confirm = opened && !confirmed && document.body.innerText.includes('结束投屏？') && button('结束');
    if (confirm) {
      confirmed = true;
      confirm.click();
    }
    const end = !opened && button('结束投屏');
    if (end) {
      opened = true;
      end.click();
    }
    await new Promise(resolve => setTimeout(resolve, 60));
  }
  return false;
})();
