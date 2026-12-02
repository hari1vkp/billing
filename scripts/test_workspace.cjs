const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');
const ts = require('../frontend/node_modules/typescript');
const keys = ['onboarding', 'preferences', 'held-bills', 'active-cart', 'recovery'];
const documents = Object.fromEntries(keys.map(key => [key, { revision: 0, value: null }]));
const values = new Map();
class ApiError extends Error { constructor(message, status) { super(message); this.status = status; } }
let fail = false;
let holdDigest = false;
let releaseDigest;
let staleRead = null;
let holdGet = false;
let releaseGet;
const api = {
  get: async () => { const result = structuredClone(staleRead ?? documents); staleRead = null; if (holdGet) await new Promise(resolve => { releaseGet = resolve; }); return result; },
  post: async (path, { changes }) => {
    if (fail) throw new Error('Disk unavailable');
    for (const change of changes) if (documents[change.key].revision !== change.revision) throw new ApiError('Workspace changed in another window', 409);
    const result = Object.fromEntries(changes.map(change => [change.key, documents[change.key] = { value: structuredClone(change.value), revision: change.revision + 1 }]));
    return structuredClone(result);
  },
};
const context = {
  exports: {}, require: () => ({ api, ApiError }), crypto: { subtle: { digest: async (...args) => { if (holdDigest) await new Promise(resolve => { releaseDigest = resolve; }); return webcrypto.subtle.digest(...args); } } }, TextEncoder, structuredClone,
  Event: class {}, window: { dispatchEvent() {} }, document: { documentElement: { dataset: {} } },
  localStorage: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) },
};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/workspace.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, context);
const store = context.exports;
(async () => {
  const user = { id: 'owner', business_id: 'shop' };
  const onboarding = { finished: true, details: { name: 'Shop', logo: 'legacy-logo' } };
  const bill = { id: 'bill-1', label: 'Walk-in #1', createdAt: new Date().toISOString(), items: [{ product: { id: 'p', price: 10 }, quantity: 1, discount_percent: 0 }], pricingMode: 'retail', invoiceDiscountPct: 0, grandTotal: 10 };
  values.set('billflow.onboarding.v1.owner', JSON.stringify(onboarding));
  values.set('billflow_held_bills_shop', JSON.stringify({ bills: [bill], nextWalkIn: 2 }));
  values.set('billflow.color-theme', 'dark');
  assert.equal((await store.initializeWorkspace(user)).length, 0);
  assert.equal(documents.onboarding.value.details.logo, 'legacy-logo');
  assert.equal(documents['held-bills'].value.bills[0].id, 'bill-1');
  assert.equal(values.has('billflow_held_bills_shop'), false);
  assert.equal(values.has('billflow.onboarding.v1.owner'), false);
  assert.equal(Object.keys(documents.recovery.value).length, 3);
  assert.equal(context.document.documentElement.dataset.theme, 'dark');
  await Promise.all([store.writeWorkspace('onboarding', { step: 1 }), store.writeWorkspace('onboarding', { step: 2 })]);
  assert.equal(documents.onboarding.value.step, 2);
  const oldRead = structuredClone(documents);
  await store.writeWorkspace('onboarding', { step: 3 });
  staleRead = oldRead;
  const snapshot = await store.refreshWorkspace();
  assert.equal(snapshot.onboarding.value.step, 3);
  await store.writeWorkspace('onboarding', { step: 2 });
  assert.equal(snapshot.onboarding.value.step, 3);
  await store.savePreference('billflow.invoice-template', 'ledger');
  assert.equal(documents.preferences.value['billflow.color-theme'], 'dark');
  assert.equal(documents.preferences.value['billflow.invoice-template'], 'ledger');

  const heldContext = { exports: {}, require: () => store, structuredClone };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/heldBills.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, heldContext);
  const held = heldContext.exports;
  const resumed = await held.editShelf('shop', shelf => shelf.bills.shift(), result => result);
  assert.equal(resumed.result.id, 'bill-1');
  assert.equal(documents['held-bills'].value.bills.length, 0);
  assert.equal(documents['active-cart'].value.id, 'bill-1');
  fail = true;
  await assert.rejects(held.editShelf('shop', shelf => shelf.bills.push(bill)), /Disk unavailable/);
  fail = false;
  await held.editShelf('shop', shelf => shelf.bills.push(bill));
  assert.equal(documents['held-bills'].value.bills.length, 1);
  await held.editShelf('shop', shelf => shelf.bills.splice(0));
  // A later reload must not resurrect the migrated browser bill.
  values.set('billflow_held_bills_shop', JSON.stringify({ bills: [bill], nextWalkIn: 2 }));
  await store.initializeWorkspace(user);
  assert.equal(documents['held-bills'].value.bills.length, 0);

  values.set('billflow_held_bills_shop', JSON.stringify({ bills: [bill, { ...bill, id: 'bill-2' }], nextWalkIn: 3 }));
  await store.initializeWorkspace(user);
  assert.equal(documents['held-bills'].value.bills.length, 1);
  assert.equal(documents['held-bills'].value.bills[0].id, 'bill-2');

  fail = true;
  await assert.rejects(store.writeWorkspace('onboarding', { step: 1 }), /Disk unavailable/);
  await assert.rejects(store.flushWorkspace(), /Disk unavailable/);
  assert.equal(documents.onboarding.value.step, 2);
  fail = false;
  await store.writeWorkspace('onboarding', { step: 1 });
  await store.flushWorkspace();
  documents.onboarding.revision++;
  await assert.rejects(store.writeWorkspace('onboarding', { step: 2 }), /another window/);
  assert.equal(documents.onboarding.value.step, 1);

  values.set('billflow.onboarding.v1.late', JSON.stringify({ finished: true, details: { name: 'Old account' } }));
  holdDigest = true;
  const late = store.initializeWorkspace({ id: 'late', business_id: 'old-shop' });
  while (!releaseDigest) await new Promise(resolve => setImmediate(resolve));
  store.clearWorkspace(); holdDigest = false;
  await store.initializeWorkspace({ id: 'new-owner', business_id: 'new-shop' });
  releaseDigest();
  await assert.rejects(late, /account changed/);
  assert.equal(values.has('billflow.onboarding.v1.late'), true);
  holdGet = true;
  const oldLoad = store.initializeWorkspace({ id: 'late', business_id: 'old-shop' });
  while (!releaseGet) await new Promise(resolve => setImmediate(resolve));
  store.clearWorkspace(); holdGet = false;
  await store.initializeWorkspace({ id: 'new-owner', business_id: 'new-shop' });
  releaseGet();
  await assert.rejects(oldLoad, /account changed/);
  store.clearWorkspace();
  await assert.rejects(store.writeWorkspace('onboarding', {}), /not ready/);
  console.log('Passed workspace migration/recovery, queue ordering, merged preferences, atomic resume, no resurrection, disk failure and stale-write protection.');
})().catch(error => { console.error(error); process.exitCode = 1; });
