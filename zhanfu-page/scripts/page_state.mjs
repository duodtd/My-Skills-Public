import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile, rename, unlink } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

async function stateIo(operation) {
  for (let attempt = 0; ; attempt++) {
    try { return await operation(); }
    catch (error) {
      // Windows can briefly lock a file while another process replaces it.
      // Preserve atomic replacement; never delete the live state to force a write.
      if (process.platform !== 'win32' || !['EPERM', 'EACCES', 'EBUSY'].includes(error.code) || attempt >= 8) throw error;
      await new Promise(resolve => setTimeout(resolve, Math.min(10 * 2 ** attempt, 100)));
    }
  }
}

export async function createSelectionState(port, timeout, directory) {
  const response = await fetch(`http://127.0.0.1:${port}/json/version`, { signal: AbortSignal.timeout(timeout) });
  if (!response.ok) throw new Error(`CDP discovery HTTP ${response.status}`);
  const version = await response.json();
  if (!version.webSocketDebuggerUrl) throw new Error('CDP discovery did not return a browser WebSocket URL');
  const identity = createHash('sha256').update(`${port}:${version.webSocketDebuggerUrl}`).digest('hex');
  const root = path.resolve(directory || process.env.ZHANFU_PAGE_STATE_DIR || path.join(
    process.platform === 'win32' ? (process.env.APPDATA || os.homedir()) : path.join(os.homedir(), '.local', 'state'),
    'ZhanFu', 'page',
  ));
  const file = path.join(root, `${identity}.json`);
  return {
    async read() {
      try { return JSON.parse(await stateIo(() => readFile(file, 'utf8'))).targetId || null; }
      catch (error) { if (error.code === 'ENOENT' || error instanceof SyntaxError) return null; throw error; }
    },
    async select(targetId) {
      await mkdir(root, { recursive: true });
      const temporary = `${file}.${randomUUID()}.tmp`;
      try {
        await writeFile(temporary, JSON.stringify({ targetId, updatedAt: new Date().toISOString() }), { mode: 0o600 });
        await stateIo(() => rename(temporary, file));
      } finally { await stateIo(() => unlink(temporary)).catch(error => { if (error.code !== 'ENOENT') throw error; }); }
    },
  };
}
