import { randomUUID } from 'node:crypto';

export async function takeSnapshot(frame, maxItems) {
  return frame.evaluate(({ id, maxItems }) => {
    const key = Symbol.for('zhanfu.page.snapshot.runtime');
    let runtime = globalThis[key];
    if (!runtime) {
      runtime = { generation: 0, snapshots: new Map() };
      runtime.observer = new MutationObserver(() => { runtime.generation++; });
      runtime.observer.observe(document, { childList: true, subtree: true, attributes: true, characterData: true });
      globalThis[key] = runtime;
    }
    if (runtime.observer.takeRecords().length) runtime.generation++;
    const candidates = [];
    const selector = 'a[href],button,input:not([type="hidden"]),textarea,select,[role],h1,h2,h3,[contenteditable="true"]';
    const scan = root => {
      for (const element of root.querySelectorAll(selector)) {
        const rect = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        if (rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none') candidates.push(element);
      }
      for (const element of root.querySelectorAll('*')) if (element.shadowRoot) {
        runtime.observer.observe(element.shadowRoot, { childList: true, subtree: true, attributes: true, characterData: true });
        scan(element.shadowRoot);
      }
    };
    scan(document);
    const nodes = candidates.slice(0, maxItems);
    const items = nodes.map((element, index) => ({
      ref: `zf:${id}:${index}`,
      tag: element.localName,
      role: element.getAttribute('role') || null,
      name: (element.getAttribute('aria-label') || element.labels?.[0]?.innerText || element.innerText || element.getAttribute('placeholder') || element.getAttribute('name') || '').trim().slice(0, 200),
      type: element.getAttribute('type'),
      disabled: element.matches(':disabled') || element.getAttribute('aria-disabled') === 'true',
      href: element.getAttribute('href'),
    }));
    runtime.snapshots.set(id, { generation: runtime.generation, createdAt: Date.now(), nodes });
    while (runtime.snapshots.size > 5) runtime.snapshots.delete(runtime.snapshots.keys().next().value);
    return { snapshotId: id, generation: runtime.generation, items, total: candidates.length, truncated: candidates.length > maxItems, expiresInMs: 120000 };
  }, { id: randomUUID(), maxItems });
}

export async function resolveRef(frame, ref) {
  const match = /^zf:([0-9a-f-]{36}):(\d+)$/.exec(ref);
  if (!match) throw Object.assign(new Error('Invalid snapshot ref'), { status: 'invalid_args' });
  const [_, id, index] = match;
  const handle = await frame.evaluateHandle(({ id, index }) => {
    const runtime = globalThis[Symbol.for('zhanfu.page.snapshot.runtime')];
    if (runtime?.observer.takeRecords().length) runtime.generation++;
    const snapshot = runtime?.snapshots.get(id);
    if (!snapshot || Date.now() - snapshot.createdAt > 120000 || snapshot.generation !== runtime.generation) return null;
    const element = snapshot.nodes[Number(index)];
    return element?.isConnected ? element : null;
  }, { id, index });
  const element = handle.asElement();
  if (!element) {
    await handle.dispose();
    throw Object.assign(new Error('Snapshot ref expired or page changed; take a new snapshot'), { status: 'stale_ref' });
  }
  return element;
}
