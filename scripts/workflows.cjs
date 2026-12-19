// Exercise the actual github-script blocks with an in-memory API. No issues are posted.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

async function simulate(file, runs, expectAlert) {
  const source = fs.readFileSync('.github/workflows/' + file + '.yml', 'utf8');
  const script = source.split('script: |\n').at(-1);
  const calls = [];
  let failed = false;
  const github = {rest: {
    actions: {listWorkflowRuns: async () => {
      if (!runs) throw Error('API unavailable');
      return {data: {workflow_runs: runs}};
    }},
    issues: {create: async issue => calls.push(issue)}
  }};
  const context = {repo: {owner: 'admin'}, runId: 1};
  const core = {setFailed: () => { failed = true; }};
  await new AsyncFunction('github', 'context', 'core', script)(github, context, core);
  assert.equal(failed, expectAlert);
  assert.equal(calls.length, Number(expectAlert));
  if (expectAlert) assert.match(calls[0].body, /@admin/);
}

(async () => {
  const date = new Date(Date.now()+7*3600000).toISOString().slice(0,10);
  const runs = ['02:15','05:00'].map(time => ({created_at: date+'T'+time+':00Z', conclusion:'success'}));
  await simulate('monitor', runs, false);
  await simulate('monitor', runs.slice(1), true);
  await simulate('monitor', runs.slice(0,1), true);
  await simulate('monitor', null, true);
  runs[1].conclusion = 'failure';
  await simulate('monitor', runs, true);
  await simulate('daily', null, true);
  console.log('PASS: 6 workflow notification scenarios');
})();
