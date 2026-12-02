// Exercise the real storage/migration code without a browser or new test dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const values = new Map();
const persisted = new Map();
const context = {
  require: () => ({ writeWorkspace: async (key, value) => persisted.set(key, value) }),
  exports: {},
  localStorage: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) },
};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/onboarding/state.ts', 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, context);
const { saveOnboarding, readOnboarding, migrateOnboardingLogo, primeOnboarding } = context.exports;
const legacy = id => primeOnboarding(id,  { region: 'IN', step: 1, finished: true, done: {}, details: { name: 'Shop', logo: 'old-logo' } });
(async () => {
  legacy('owner');
  let saves = 0;
  const saved = await migrateOnboardingLogo('owner', { logo_url: null }, async logo => {
    saves++; assert.equal(logo, 'old-logo'); return { logo_url: 'normalized-logo' };
  });
  assert.equal(saved.logo_url, 'normalized-logo');
  assert.equal(readOnboarding('owner').details.logo, undefined);
  assert.equal(persisted.get('onboarding').details.logo, undefined);
  await migrateOnboardingLogo('owner', { logo_url: null }, async () => { throw Error('Removed logo must not return'); });
  assert.equal(saves, 1);

  legacy('existing');
  const current = await migrateOnboardingLogo('existing', { logo_url: 'settings-logo' }, async () => { throw Error('Do not overwrite Settings'); });
  assert.equal(current.logo_url, 'settings-logo');
  assert.equal(readOnboarding('existing').details.logo, undefined);

  legacy('retry');
  await assert.rejects(migrateOnboardingLogo('retry', { logo_url: null }, async () => { throw Error('Save failed'); }), /Save failed/);
  assert.equal(readOnboarding('retry').details.logo, 'old-logo');
  await migrateOnboardingLogo('retry', { logo_url: null }, async () => ({ logo_url: 'retried-logo' }));
  assert.equal(readOnboarding('retry').details.logo, undefined);

  await saveOnboarding('draft', { region: 'IN', step: 1, done: {}, details: { logo: 'unfinished-logo' } });
  await migrateOnboardingLogo('draft', { logo_url: null }, async () => { throw Error('Do not publish an unfinished draft'); });
  assert.equal(readOnboarding('draft').details.logo, 'unfinished-logo');
  await migrateOnboardingLogo('another-owner', { logo_url: null }, async () => { throw Error('Do not read another owner’s logo'); });
  console.log('Passed: legacy import, authoritative Settings logo, removal, retry, draft and account isolation.');
})().catch(error => { console.error(error); process.exitCode = 1; });
