#!/usr/bin/env node
import { createRequire } from 'node:module';
import { loadPlaywright } from './dependencies.mjs';

try {
  await loadPlaywright();
  const require = createRequire(import.meta.url);
  const version = require('playwright/package.json').version;
  console.log('RESULT_JSON=' + JSON.stringify({ ok: true, status: 'ready', nodeVersion: process.versions.node, playwrightVersion: version }));
} catch (error) {
  console.log('RESULT_JSON=' + JSON.stringify({ ok: false, status: error.status ?? 'dependency_check_failed', dependency: error.dependency, message: error.message, install: error.install }));
  process.exitCode = 1;
}
