(() => {
  if (globalThis.linkDeskVideoCapture) return;
  let recording;

  function frame() {
    const video = document.querySelector('video');
    if (!video?.videoWidth || video.readyState < 2 || video.paused || video.ended) {
      throw new Error('video unavailable');
    }
    return video;
  }

  globalThis.linkDeskVideoCapture = {
    screenshot() {
      const video = frame();
      if (video.videoWidth * video.videoHeight > 24_000_000) throw new Error('frame too large');
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext('2d').drawImage(video, 0, 0);
      return canvas.toDataURL('image/png').slice('data:image/png;base64,'.length);
    },
    start() {
      const video = frame();
      const type = ['video/mp4;codecs=avc1', 'video/mp4'].find(value => MediaRecorder.isTypeSupported(value));
      if (!type || recording) throw new Error('recording unavailable');
      const input = video.srcObject instanceof MediaStream ? video.srcObject : video.captureStream();
      const sourceTracks = input.getVideoTracks();
      if (!sourceTracks.length) throw new Error('no video track');
      const stream = new MediaStream(sourceTracks.map(track => track.clone()));
      let recorder;
      try {
        recorder = new MediaRecorder(stream, {
          mimeType: type, videoBitsPerSecond: 12_000_000, videoKeyFrameIntervalDuration: 1000
        });
      } catch (error) {
        stream.getTracks().forEach(track => track.stop());
        throw error;
      }
      const stop = () => { if (recorder.state !== 'inactive') recorder.stop(); };
      const cleanup = () => {
        stream.getTracks().forEach(track => track.stop());
        sourceTracks.forEach(track => track.removeEventListener('ended', stop));
        video.removeEventListener('ended', stop);
      };
      const state = { recorder, cleanup, chunks: [], waiting: Promise.resolve(), queued: 0, finished: false, failed: false };
      recorder.ondataavailable = event => {
        if (!event.data.size || state.failed) return;
        state.queued += event.data.size;
        if (state.queued > 48 * 1024 * 1024) {
          state.failed = true;
          if (recorder.state !== 'inactive') recorder.stop();
          return;
        }
        state.waiting = state.waiting.then(async () => {
          state.chunks.push(new Uint8Array(await event.data.arrayBuffer()).toBase64());
        }).catch(() => { state.failed = true; });
      };
      recorder.onerror = () => { state.failed = true; };
      recorder.onstop = () => {
        state.waiting = state.waiting.then(() => {
          state.finished = true;
          cleanup();
        });
      };
      try {
        recorder.start(500);
        recording = state;
        sourceTracks.forEach(track => track.addEventListener('ended', stop, { once: true }));
        video.addEventListener('ended', stop, { once: true });
      } catch (error) {
        cleanup();
        throw error;
      }
    },
    stop() {
      if (recording && recording.recorder.state !== 'inactive') recording.recorder.stop();
    },
    discard() {
      if (!recording) return;
      this.stop();
      recording.cleanup();
      recording = undefined;
    },
    take() {
      if (!recording) throw new Error('recording unavailable');
      const state = recording;
      const chunks = state.chunks.splice(0);
      state.queued -= chunks.reduce((size, chunk) => size + Math.floor(chunk.length * 3 / 4) -
        (chunk.endsWith('==') ? 2 : chunk.endsWith('=') ? 1 : 0), 0);
      if (state.finished) recording = undefined;
      return { chunks, finished: state.finished, failed: state.failed };
    }
  };
})();
