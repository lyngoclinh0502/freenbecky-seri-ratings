const assert=require('node:assert/strict');
const {assess,notify,ids,check}=require('./health.cjs');
const now=Date.parse('2026-12-19T06:15:00Z');
const fresh=new Date(now).toISOString();
const snapshot={checked:fresh,items:{}};
for(const [site,slugs] of Object.entries(ids))
  for(const slug of slugs) snapshot.items[site+'/'+slug]={verified:fresh,stale:false};
const runs=['09:15','12:00'].map((slot,i)=>({
  display_title:'Ratings '+slot+' Bangkok',created_at:'2026-12-19T05:0'+i+':00Z',
  conclusion:'success',status:'completed'
}));
const inspect=(r=runs,d='success')=>assess(snapshot,now,r,d);
assert.deepEqual(inspect(),{problems:[],notes:['09:15 delayed']});
assert.ok(inspect([runs[0]]).problems.includes('12:00 not started'));
assert.ok(inspect([...runs,runs[0]]).notes.includes('09:15 duplicate'));
assert.ok(inspect([{...runs[0],conclusion:'failure'},runs[1]]).problems.includes('09:15 failure'));
assert.ok(inspect([...runs.slice(0,1),{...runs[1],run_started_at:fresh,status:'in_progress'}]).notes.includes('12:00 running'));
assert.ok(inspect([{...runs[0],status:'queued'},runs[1]]).problems.includes('09:15 queued'));
assert.ok(inspect(runs,'failure').problems.includes('Deployment failure'));
snapshot.items['IMDb/tt23725386']={verified:'2026-12-17T00:00:00Z',error:'untrusted'};
assert.deepEqual(inspect().problems,['IMDb / GAP — not verified today']);
for (const error of ['worker','circuit_open','network']) {
  snapshot.items['IMDb/tt23725386'].error=error;
  assert.deepEqual(inspect().problems,['IMDb / GAP — '+error]);
}
snapshot.checked='2026-12-17T00:00:00Z';
assert.ok(inspect().problems.includes('Snapshot missing or outdated'));
const context={repo:{owner:'admin',repo:'board'},serverUrl:'https://github.com',runId:42};
let open=[],calls=[];
const github={paginate:async()=>open,rest:{
  repos:{get:async()=>({data:{has_issues:true}})},
  issues:{
    create:async body=>{calls.push('create');open.push({...body,number:1,user:{login:'github-actions[bot]'}})},
    update:async body=>calls.push(body.state||'update'),
    createComment:async body=>{assert.match(body.body,/Recovered/);calls.push('recovery')}
  }
}};
(async()=>{
  await assert.rejects(check({context:{ref:'refs/heads/v1.4-staging'}}),/Only main/);
  for(const problems of [['network'],['network'],[]]) await notify(github,context,problems,now,'daily');
  assert.deepEqual(calls,['create','update','recovery','closed']);
  assert.ok(open[0].body.includes('@admin') && open[0].body.includes('/runs/42'));
  github.rest.repos.get=async()=>({data:{has_issues:false}});
  await assert.rejects(notify(github,context,['error'],now,'daily'),/disabled/);
  console.log('PASS simulated watchdog, freshness, duplicate suppression, recovery, disabled Issues and staging guard');
})();
