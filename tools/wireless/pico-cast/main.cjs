'use strict';
const { app, BaseWindow, WebContentsView, ipcMain, session } = require('electron');
const { createInterface } = require('node:readline');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { CastMedia } = require('./media.cjs');

let window;
let quitting = false;
let exitCode = 0;
let receiveState;
let beforeClose;
let requestClose = () => send('close');
let current = {};
const send = action => process.stdout.write(action + '\n');

async function quit(code = 0) {
  if (quitting) return;
  quitting = true;
  exitCode = code;
  try {
    await beforeClose?.();
  } finally {
    if (window && !window.isDestroyed()) window.close();
    app.exit(code);
  }
}

function failStartup(error) {
  if (quitting) return;
  const detail = error instanceof Error ? error.name : 'Error';
  const location = error?.stack?.match(/main\.cjs:\d+:\d+/)?.[0] ?? '';
  const code = typeof error?.code === 'string' && /^[A-Z0-9_]+$/.test(error.code) ? error.code : '';
  console.error('LinkDeskCast startup failed: %s %s %s', detail, code, location);
  send('failure');
  quit(1);
}

function bringForward() {
  if (!window || window.isDestroyed()) return;
  if (window.isMinimized()) window.restore();
  window.show();
  if (process.platform === 'darwin') app.focus({ steal: true });
  window.focus();
}

process.on('uncaughtException', failStartup);
process.on('unhandledRejection', failStartup);
process.on('SIGTERM', () => quit());
app.on('before-quit', event => {
  if (!quitting && window && !window.isDestroyed()) {
    event.preventDefault();
    requestClose();
  }
});

const address = new URL(process.argv[2]);
const profile = process.argv[3];
const captures = process.argv[4];
const octets = address.hostname.split('.').map(Number);
const isPrivate = octets.length === 4 && (
  octets[0] === 10 ||
  (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31) ||
  (octets[0] === 192 && octets[1] === 168));
if (!isPrivate || !['http:', 'https:'].includes(address.protocol) || address.port !== '3342' ||
    address.pathname !== '/cast' || address.username || address.password || address.search || address.hash) {
  throw new Error('头显投屏地址无效。');
}
app.setPath('userData', profile);
app.setPath('sessionData', profile);
app.setName('VR LinkDesk');
const controlsFile = join(__dirname, 'toolbar.html');
const controlsURL = pathToFileURL(controlsFile).href;
const releaseScript = readFileSync(join(__dirname, 'release-session.js'), 'utf8');

const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on('line', line => {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    console.error('LinkDeskCastBridge invalid message');
    return;
  }
  if (message.command === 'close') quit();
  else if (message.command === 'raise') bringForward();
  else {
    current = message;
    receiveState?.();
  }
});
input.on('close', () => quit());

app.whenReady().then(() => {
  if (quitting) return;
  if (process.platform === 'darwin') app.setActivationPolicy('accessory');
  window = new BaseWindow({ title: '实时画面', width: 960, height: 640,
    minWidth: 480, minHeight: 330, autoHideMenuBar: true, show: false });
  const preferences = { sandbox: true, contextIsolation: true, nodeIntegration: false,
    devTools: false, webSecurity: true, webviewTag: false };
  const castSession = session.fromPartition('linkdesk-pico-cast');
  castSession.setPermissionCheckHandler(() => false);
  castSession.setPermissionRequestHandler((_, _permission, allow) => allow(false));
  castSession.on('will-download', (event) => event.preventDefault());
  const view = new WebContentsView({ webPreferences: {
    ...preferences, session: castSession, autoplayPolicy: 'no-user-gesture-required'
  } });
  const toolbar = new WebContentsView({ webPreferences: {
    ...preferences, partition: 'linkdesk-cast-controls', preload: join(__dirname, 'toolbar-preload.cjs')
  } });
  const notice = new WebContentsView({ webPreferences: {
    ...preferences, partition: 'linkdesk-cast-controls', preload: join(__dirname, 'toolbar-preload.cjs')
  } });
  const browser = view.webContents;
  const controls = toolbar.webContents;
  const media = new CastMedia(browser, captures);
  let shooting = false;
  let screenshotWork;
  let recordingBusy = false;
  let recordingWork;
  let askingToClose = false;
  let recordingStarted = 0;
  let drain;
  let captureNotice = '';
  let captureError = false;
  browser.setAudioMuted(true);
  for (const contents of [browser, controls, notice.webContents]) {
    contents.setWindowOpenHandler(() => ({ action: 'deny' }));
    contents.on('will-attach-webview', event => event.preventDefault());
  }
  const check = details => {
    if (URL.parse(details.url)?.origin !== address.origin) details.preventDefault();
  };
  browser.on('will-frame-navigate', check);
  browser.on('will-redirect', check);
  controls.on('will-navigate', event => event.preventDefault());
  controls.on('will-redirect', event => event.preventDefault());
  window.contentView.addChildView(view);
  window.contentView.addChildView(toolbar);
  window.contentView.addChildView(notice);
  let covering = true;
  let castNotice = '正在连接头显画面…';
  let castError = false;
  notice.setBackgroundColor('#050505');
  notice.webContents.on('will-navigate', event => event.preventDefault());
  notice.webContents.on('will-redirect', event => event.preventDefault());
  const fit = () => {
    const [width, height] = window.getContentSize();
    const controlsHeight = 55;
    view.setBounds({ x: 0, y: 0, width, height: height - controlsHeight });
    toolbar.setBounds({ x: 0, y: height - controlsHeight, width, height: controlsHeight });
    notice.setBounds(covering ? { x: 0, y: 0, width, height: height - controlsHeight }
      : { x: width - 330, y: 9, width: 320, height: 68 });
  };
  window.on('resize', fit);
  fit();
  let probe;
  window.on('close', event => {
    if (!quitting) {
      event.preventDefault();
      requestClose();
    }
  });
  window.on('closed', () => {
    clearInterval(probe);
    clearInterval(drain);
    for (const contents of [browser, controls, notice.webContents]) {
      if (!contents.isDestroyed()) contents.close();
    }
    app.exit(exitCode);
  });
  function refreshNotice() {
    if (window.isDestroyed()) return;
    const message = { notice: captureNotice || current.notice || castNotice,
      failed: captureNotice ? captureError : current.notice ? current.failed : castError };
    notice.setVisible(covering || Boolean(message.notice));
    notice.setBackgroundColor(covering ? '#050505' : '#00000000');
    notice.webContents.send('linkdesk-cast-state', message);
    controls.send('linkdesk-cast-state', {
      videoLive: carriedVideo && !askingToClose, shooting, recording: Boolean(media.recording),
      stopping: recordingBusy || askingToClose,
      retry: covering && !attemptInProgress && !media.recording && !askingToClose
    });
    fit();
  }
  function reportCapture(message, error = false) {
    captureNotice = message;
    captureError = error;
    refreshNotice();
    setTimeout(() => {
      if (captureNotice === message) {
        captureNotice = '';
        refreshNotice();
      }
    }, 4000);
  }
  async function shoot() {
    if (!carriedVideo || shooting || quitting || askingToClose) return;
    shooting = true;
    send('media-busy');
    send('screenshot-started');
    refreshNotice();
    try {
      await media.screenshot();
      send('screenshot-saved');
      reportCapture('截图已保存到本机。');
    } catch {
      send('screenshot-failed');
      reportCapture('无法保存当前画面，请检查投屏与本机存储空间。', true);
    } finally {
      shooting = false;
      if (!media.recording && !recordingBusy) send('media-idle');
      refreshNotice();
    }
  }
  async function stopRecording() {
    if (recordingBusy) return recordingWork;
    if (!media.recording) return;
    recordingBusy = true;
    send('recording-saving');
    refreshNotice();
    recordingWork = (async () => {
      try {
        const result = await media.end();
        send('recording-saved');
        reportCapture(result.interrupted ? '投屏已中断，已保存可播放的录屏片段。' : '录屏已保存到本机。');
      } catch {
        send('recording-failed');
        reportCapture('录屏保存失败，请检查投屏与本机存储空间。', true);
      } finally {
        recordingBusy = false;
        recordingWork = undefined;
        if (!shooting) send('media-idle');
        refreshNotice();
      }
    })();
    return recordingWork;
  }
  async function record() {
    if (quitting || recordingBusy || askingToClose) return;
    if (media.recording) {
      await recordingWork?.catch(() => {});
      await stopRecording();
      return;
    }
    if (!carriedVideo) return;
    recordingBusy = true;
    send('media-busy');
    refreshNotice();
    recordingWork = (async () => {
      try {
        await media.begin();
        send('recording-started');
        recordingStarted = Date.now();
      } catch {
        send('recording-failed');
        if (!shooting) send('media-idle');
        reportCapture('无法开始录屏，请确认投屏画面正在播放。', true);
      } finally {
        recordingBusy = false;
        recordingWork = undefined;
        refreshNotice();
      }
    })();
    await recordingWork;
  }
  let closeWork;
  beforeClose = () => closeWork ??= (async () => {
    clearInterval(probe);
    clearInterval(drain);
    await recordingWork?.catch(() => {});
    await Promise.all([stopRecording(), screenshotWork]);
    if (sessionPlayed) send(await releaseSession() ? 'cast-release-confirmed' : 'cast-release-unconfirmed');
  })();
  requestClose = async () => {
    if (askingToClose) return;
    askingToClose = true;
    send('cast-closing');
    refreshNotice();
    try { await beforeClose(); } finally { send('close'); }
  };
  drain = setInterval(async () => {
    if (!media.recording || recordingBusy || recordingWork || quitting) return;
    if (Date.now() - recordingStarted >= 180000) {
      await stopRecording();
      return;
    }
    recordingWork = media.take();
    try {
      const finished = await recordingWork;
      recordingWork = undefined;
      if (finished) await stopRecording();
    } catch {
      recordingWork = undefined;
      await stopRecording();
    }
  }, 500);
  receiveState = refreshNotice;
  ipcMain.on('linkdesk-cast-action', (event, value) => {
    if (event.sender !== controls || event.senderFrame?.url !== controlsURL || askingToClose || quitting) return;
    if (value === 'retry' && covering && !attemptInProgress && !media.recording) connect();
    if (value === 'shoot' && !screenshotWork) {
      screenshotWork = shoot().finally(() => { screenshotWork = undefined; });
    }
    if (value === 'record') void record();
    if (value === 'close') requestClose();
  });
  let attemptInProgress = false;
  let pressed = false;
  let probing = false;
  let lastStats = 0;
  let lastFrame = 0;
  let lastCount = 0;
  let opened = 0;
  let carriedVideo = false;
  let sessionPlayed = false;
  let videoStyle;

  async function releaseSession() {
    if (browser.isDestroyed() || URL.parse(browser.getURL())?.origin !== address.origin) return false;
    covering = true;
    captureNotice = '';
    castNotice = '正在结束头显投屏…';
    castError = false;
    refreshNotice();
    let deadline;
    try {
      return await Promise.race([(async () => {
        if (videoStyle) await browser.removeInsertedCSS(videoStyle);
        return browser.executeJavaScriptInIsolatedWorld(47, [{ code: releaseScript }]);
      })(), new Promise(resolve => { deadline = setTimeout(() => resolve(false), 2200); })]);
    } catch {
      return false;
    } finally {
      clearTimeout(deadline);
    }
  }

  function failure(message) {
    covering = true;
    attemptInProgress = false;
    castNotice = message;
    castError = true;
    refreshNotice();
  }

  async function interrupt(message) {
    carriedVideo = false;
    send('cast-interrupted');
    failure(message);
    await recordingWork?.catch(() => {});
    await stopRecording();
  }

  function connect() {
    covering = true;
    pressed = false;
    carriedVideo = false;
    sessionPlayed = false;
    lastCount = 0;
    attemptInProgress = true;
    castError = false;
    castNotice = '正在连接头显画面…';
    opened = Date.now();
    refreshNotice();
    if (videoStyle) {
      void browser.removeInsertedCSS(videoStyle).catch(() => {});
      videoStyle = undefined;
    }
    browser.loadURL(address.href).catch(() => {
      if (!window.isDestroyed()) failure('网页投屏连接失败。请在头显开启「投屏至网页」后重试。');
    });
  }

  controls.on('did-finish-load', refreshNotice);
  notice.webContents.on('did-finish-load', refreshNotice);
  notice.webContents.loadFile(join(__dirname, 'notice.html')).catch(() => {});
  browser.on('did-start-navigation', details => {
    if (!askingToClose && !quitting && details.isMainFrame && !details.isSameDocument && carriedVideo) {
      void interrupt('投屏画面已中断，请重试。');
    }
  });
  browser.on('render-process-gone', () => {
    if (!askingToClose && !quitting) void interrupt('投屏画面已中断，请重试。');
  });
  controls.loadFile(controlsFile).then(() => {
    if (quitting) return;
    bringForward();
    send('ready');
    connect();
  }).catch(failStartup);
  const waitingTimedOut = '等待投屏画面超时。若头显出现确认提示，请选择允许；也可重试。';
  probe = setInterval(async () => {
    if (probing || browser.isDestroyed() || (!attemptInProgress && !carriedVideo)) return;
    probing = true;
    try {
      const observation = await browser.executeJavaScriptInIsolatedWorld(47, [{ code: `
        (() => {
          const v = document.querySelector('video');
          if (v?.videoWidth && v.readyState >= 2 && !v.paused) {
            const q = v.getVideoPlaybackQuality();
            if (q.totalVideoFrames > 0 || v.currentTime > 0) {
              return { video: [v.videoWidth, v.videoHeight, v.currentTime, q.totalVideoFrames, q.droppedVideoFrames] };
            }
          }
          const text = document.body?.innerText ?? '';
          if (text.includes('该 PICO 设备不接受投屏')) return { declined: true };
          if (!${pressed} && ${attemptInProgress}) {
            const start = Array.from(document.querySelectorAll('button,[role="button"]')).find(
              button => (button.innerText || button.textContent).trim() === '建立投屏' && !button.disabled &&
                        button.getAttribute('aria-disabled') !== 'true' && button.getClientRects().length &&
                        getComputedStyle(button).visibility === 'visible');
            if (start) {
              start.click();
              return { requested: true };
            }
          }
          return { waiting: Boolean(v?.getClientRects().length) };
        })()` }]);
      if (window.isDestroyed() || askingToClose || quitting) return;
      if (observation?.video) {
        if (pressed) sessionPlayed = true;
        const frameCount = observation.video[3];
        if (frameCount !== lastCount || covering) {
          lastFrame = Date.now();
          lastCount = frameCount;
        }
        if (covering) {
          videoStyle = await browser.insertCSS(
            'html,body{background:#050505!important}body *{visibility:hidden!important}video{' +
            'visibility:visible!important;position:fixed!important;inset:0!important;width:100%!important;' +
            'height:100%!important;object-fit:contain!important;z-index:2147483647!important}'
          );
          covering = false;
          carriedVideo = true;
          send('cast-playing');
          attemptInProgress = false;
          castNotice = '';
          castError = false;
          refreshNotice();
        }
        if (Date.now() - lastFrame > 5000) {
          await interrupt('投屏画面已停止更新，请重试。');
          return;
        }
        if (Date.now() - lastStats >= 5000) {
          lastStats = Date.now();
          console.error('LinkDeskCastPlayback px=%s×%s seconds=%s frames=%s dropped=%s', ...observation.video);
        }
      } else if (observation?.declined) {
        await interrupt('头显未接受投屏。请重试，若头显出现确认提示，再选择允许。');
      } else if (observation?.requested && !pressed) {
        pressed = true;
        castNotice = '正在等待头显画面…';
        refreshNotice();
      } else if (attemptInProgress && Date.now() - opened > 45000) {
        failure(waitingTimedOut);
      } else if (carriedVideo && (!observation?.waiting || Date.now() - lastFrame > 5000)) {
        await interrupt('投屏画面已中断，请重试。');
      }
    } catch {
      if (!window.isDestroyed() && attemptInProgress && Date.now() - opened > 45000) {
        failure(waitingTimedOut);
      }
    } finally {
      probing = false;
    }
  }, 750);
}).catch(failStartup);
