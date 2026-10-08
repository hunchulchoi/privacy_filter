// Only static application assets are fetched. File bytes travel through
// postMessage to a worker in this tab, never through HTTP or browser storage.
class LocalProcessor {
  constructor(onProgress) {
    this.onProgress = onProgress;
    this.worker = null;
    this.pending = new Map();
    this.nextId = 0;
    this.downloadURLs = new Set();
  }

  start() {
    if (this.worker) return this.ready;
    const worker = new Worker('/static/local-worker.js', { type: 'module' });
    this.worker = worker;
    this.ready = new Promise((resolve, reject) => {
      this.rejectReady = reject;
      worker.onmessage = event => {
        const message = event.data;
        if (message.progress) this.onProgress(message.progress);
        if (message.ready) {
          this.onProgress('브라우저에서 처리 · 파일 전송 없음');
          resolve();
        }
        if (message.fatal) this.fail(message.fatal);
        const waiting = this.pending.get(message.id);
        if (!waiting) return;
        this.pending.delete(message.id);
        if (message.error) waiting.reject(new Error(message.error));
        else waiting.resolve(message.result);
      };
      worker.onerror = event => {
        event.preventDefault();
        this.fail('이 브라우저에서 처리 도구를 실행하지 못했습니다. 최신 브라우저에서 다시 시도해 주세요.');
      };
    });
    // Initialization may start before the user selects a file.
    this.ready.catch(() => {});
    return this.ready;
  }

  fail(message) {
    this.onProgress(message);
    this.rejectReady?.(new Error(message));
    for (const waiting of this.pending.values()) waiting.reject(new Error(message));
    this.pending.clear();
    this.worker?.terminate();
    this.worker = null;
  }

  async request(action, payload = {}, data) {
    await this.start();
    return new Promise((resolve, reject) => {
      const id = ++this.nextId;
      this.pending.set(id, { resolve, reject });
      this.worker.postMessage({ id, action, payload, data }, data ? [data] : []);
    });
  }

  async download(action, payload) {
    const result = await this.request(action, payload);
    const type = action === 'zip' ? 'application/zip' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
    const url = URL.createObjectURL(new Blob([result.data], { type }));
    this.downloadURLs.add(url);
    const link = document.createElement('a');
    link.href = url;
    link.download = result.name;
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => { URL.revokeObjectURL(url); this.downloadURLs.delete(url); }, 30_000);
  }

  reset() {
    this.worker?.terminate();
    this.worker = null;
    const error = new Error('작업이 종료되었습니다');
    this.rejectReady?.(error);
    for (const waiting of this.pending.values()) waiting.reject(error);
    this.pending.clear();
    this.ready = null;
    for (const url of this.downloadURLs) URL.revokeObjectURL(url);
    this.downloadURLs.clear();
    this.onProgress('브라우저에서 처리 · 파일 전송 없음');
  }
}
