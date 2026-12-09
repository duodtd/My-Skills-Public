import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const scriptsDirectory = path.dirname(fileURLToPath(import.meta.url));

export async function loadPlaywright() {
  const major = Number(process.versions.node.split('.')[0]);
  if (major < 20) {
    throw Object.assign(new Error('This page skill requires Node.js >=20; install a supported Node.js LTS and recheck.'), { status: 'runtime_unsupported' });
  }
  try {
    const module = await import('playwright');
    if (typeof module.chromium?.connectOverCDP !== 'function') throw new Error('Playwright CDP API is unavailable');
    return module;
  } catch (cause) {
    throw Object.assign(new Error('Playwright is missing or cannot load. Install the skill-local dependencies, recheck, then resume the pending action.'), {
      status: 'dependency_missing',
      dependency: 'playwright',
      install: {
        executable: process.platform === 'win32' ? 'npm.cmd' : 'npm',
        args: ['ci', '--ignore-scripts', '--no-audit', '--no-fund'],
        cwd: scriptsDirectory,
      },
      cause,
    });
  }
}
