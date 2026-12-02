const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
function load(backendFetch) {
  const values = new Map();
  const context = { exports: {}, Headers, URLSearchParams, FormData,
    window: { location: { pathname: '/admin', href: '' } },
    localStorage: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) },
    require: () => ({ backendFetch, downloadNative() {} }),
  };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/api/client.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, context);
  return context.exports;
}
const response = (status, data = {}) => new Response(JSON.stringify(data), { status });
(async () => {
  let release, refreshes = 0;
  const first = load(async path => {
    if (path === '/auth/refresh') { refreshes++; return response(200, { access_token: 'B2', refresh_token: 'BR2' }); }
    if (!release) return new Promise(resolve => { release = resolve; });
    return response(200);
  });
  first.setTokens('A', 'AR');
  const oldWrite = first.fetchWithAuth('/workspace-state', { method: 'POST', body: '{}' });
  first.setTokens('B', 'BR');
  release(response(401));
  await assert.rejects(oldWrite, /account changed/);
  assert.equal(refreshes, 0);
  assert.equal(first.getToken(), 'B');

  let releaseRefresh;
  const second = load(async path => {
    if (path === '/auth/refresh') return new Promise(resolve => { releaseRefresh = resolve; });
    return response(401);
  });
  second.setTokens('A', 'AR');
  const oldRefresh = second.fetchWithAuth('/business');
  while (!releaseRefresh) await new Promise(resolve => setImmediate(resolve));
  second.setTokens('B', 'BR');
  releaseRefresh(response(200, { access_token: 'A2', refresh_token: 'AR2' }));
  await assert.rejects(oldRefresh, /account changed/);
  assert.equal(second.getToken(), 'B');

  let calls = 0;
  const third = load(async (path, init) => {
    if (path === '/auth/refresh') { calls++; await new Promise(resolve => setTimeout(resolve, 10)); return response(200, { access_token: 'A2', refresh_token: 'AR2' }); }
    return response(init.headers.get('Authorization') === 'Bearer A2' ? 200 : 401);
  });
  third.setTokens('A', 'AR');
  const results = await Promise.all([third.fetchWithAuth('/business'), third.fetchWithAuth('/workspace-state')]);
  assert.equal(calls, 1);
  assert.equal(results.every(value => value.status === 200), true);
  assert.equal(third.getToken(), 'A2');
  console.log('Passed stale-request cancellation, refresh/account-switch isolation and same-account single-flight refresh.');
})().catch(error => { console.error(error); process.exitCode = 1; });
