import { loadPyodide } from './vendor/pyodide/314.0.7/pyodide.mjs';

const runtimeURL = new URL('./vendor/pyodide/314.0.7/', import.meta.url).href;
let python;
let dispatch;

const ready = (async () => {
  self.postMessage({ progress: '브라우저 처리 도구를 준비하고 있습니다…' });
  python = await loadPyodide({ indexURL: runtimeURL, stdout: () => {}, stderr: () => {} });
  await python.loadPackage('cryptography', { messageCallback: () => {}, errorCallback: () => {} });
  const wheelsResponse = await fetch(new URL('excel-wheels.json', runtimeURL));
  if (!wheelsResponse.ok) throw new Error('Missing browser libraries');
  const wheels = await wheelsResponse.json();
  python.FS.mkdirTree('/local-wheels');
  for (const name of wheels) {
    const response = await fetch(new URL(name, runtimeURL));
    if (!response.ok) throw new Error('Missing browser library');
    python.FS.writeFile(`/local-wheels/${name}`, new Uint8Array(await response.arrayBuffer()));
  }
  const coreResponse = await fetch('/runtime/core.zip');
  if (!coreResponse.ok) throw new Error('Missing conversion engine');
  python.FS.writeFile('/local-wheels/core.zip', new Uint8Array(await coreResponse.arrayBuffer()));
  python.runPython(`
import pathlib, site, sys, zipfile
for wheel in pathlib.Path('/local-wheels').glob('*.whl'):
    with zipfile.ZipFile(wheel) as package:
        package.extractall(site.getsitepackages()[0])
with zipfile.ZipFile('/local-wheels/core.zip') as package:
    package.extractall('/local-engine')
sys.path.insert(0, '/local-engine')
from app.browser_bridge import dispatch
`);
  for (const name of [...wheels, 'core.zip']) python.FS.unlink(`/local-wheels/${name}`);
  python.FS.rmdir('/local-wheels');
  dispatch = python.globals.get('dispatch');
  self.postMessage({ ready: true });
})();
// Report only a fixed message; Python tracebacks can contain file metadata.
ready.catch(() => self.postMessage({ fatal: '처리 도구를 불러오지 못했습니다. 새로고침 후 다시 시도해 주세요.' }));

let queue = Promise.resolve();
self.onmessage = event => {
  const { id, action, payload, data } = event.data;
  queue = queue.then(async () => {
    let binary;
    let result;
    try {
      await ready;
      if (data) binary = python.toPy(new Uint8Array(data));
      result = dispatch(action, JSON.stringify(payload || {}), binary);
      const output = result.toJs({ dict_converter: Object.fromEntries });
      if (output.error) {
        self.postMessage({ id, error: output.error });
      } else if (output.data) {
        // Transfer a fresh buffer, never the Python runtime's memory itself.
        output.data = output.data.slice();
        self.postMessage({ id, result: output }, [output.data.buffer]);
      } else {
        self.postMessage({ id, result: output });
      }
    } catch {
      self.postMessage({ id, error: '파일 처리 중 오류가 발생했습니다. 파일 형식과 선택한 열을 확인해 주세요.' });
    } finally {
      binary?.destroy();
      result?.destroy();
    }
  });
};
setInterval(() => {
  queue = queue.then(async () => {
    try {
      await ready;
      const result = dispatch('sweep', '{}');
      result.destroy();
    } catch { /* Worker initialization failures are already reported above. */ }
  });
}, 60_000);
