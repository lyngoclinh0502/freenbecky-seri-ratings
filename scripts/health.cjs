// Called only by main-only jobs. Never include raw provider errors or HTML.
const title = 'Rating Board • operational incident';
const marker = '<!-- rating-health-v1 -->';
const names = ['GAP','The Loyal Pin','The Air','Uranus 2324','Uranus Special Version'];
const ids = {
  IMDb: ['tt23725386','tt31790849','tt36626294','tt28766949'],
  'Sapphic Garden': ['gap','the-loyal-pin','the-air'],
  BLGLFlix: ['gap','the-loyal-pin','the-air','uranus2324'],
  MyDramaList: ['707221-gap','756591-pin-phak','784758-the-air','754739-uranus-2324','811580-uranus2325-special-version']
};
const safeErrors = new Set('network worker circuit_open http access rate_limit budget server structure extraction conflict identity dataset browser anomaly_review oversize'.split(' '));
const day = ms => new Date(ms+7*3600000).toISOString().slice(0,10);

function assess(snapshot,now,runs,deployment) {
  const problems=[], notes=[];
  const today=day(now);
  if (!snapshot || !Number.isFinite(Date.parse(snapshot.checked)) || day(Date.parse(snapshot.checked))!==today)
    problems.push('Snapshot missing or outdated');
  for(const [site,slugs] of Object.entries(ids)){
    slugs.forEach((slug,i)=>{
      const item=snapshot?.items?.[site+'/'+slug];
      if(!item || item.stale || !Number.isFinite(Date.parse(item.verified)) || day(Date.parse(item.verified))!==today)
        problems.push(site+' / '+names[i]+' — '+(safeErrors.has(item?.error)?item.error:'not verified today'));
    });
  }
  if(runs){
    for(const [tag,utc] of [['09:15','02:15'],['12:00','05:00']]){
      const scheduled=Date.parse(today+'T'+utc+':00Z');
      const matches=runs.filter(r=>r.display_title?.startsWith('Ratings '+tag+' ') && day(Date.parse(r.created_at))===today)
        .sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at));
      const run=matches[0];
      if(matches.length>1) notes.push(tag+' duplicate');
      if(!run){problems.push(tag+' not started');continue;}
      const started=Date.parse(run.run_started_at || run.created_at);
      if(started>scheduled+30*60000) notes.push(tag+' delayed');
      if(run.status!=='completed'){
        const status=run.status==='in_progress'?'running':'queued';
        (now-started>30*60000?problems:notes).push(tag+' '+status);
      }else if(run.conclusion!=='success') problems.push(tag+' '+run.conclusion);
    }
  }
  if(deployment!=='success') problems.push('Deployment '+deployment);
  return {problems,notes};
}

async function notify(github,context,problems,now,scope) {
  const repo=context.repo;
  const {data:meta}=await github.rest.repos.get(repo);
  if(!meta.has_issues) throw Error('Repository Issues disabled');
  const issues=await github.paginate(github.rest.issues.listForRepo,{...repo,state:'open',creator:'github-actions[bot]',per_page:100});
  const open=issues.find(i=>i.title===title+' / '+scope && i.body?.startsWith(marker) && i.user?.login==='github-actions[bot]');
  const link=context.serverUrl+'/'+repo.owner+'/'+repo.repo+'/actions/runs/'+context.runId;
  const stamp=new Date(now).toLocaleString('en-GB',{timeZone:'Asia/Bangkok'})+' Bangkok';
  const body=[marker,'@'+repo.owner,stamp,link,...problems].join('\n\n');
  if(problems.length){
    if(open) await github.rest.issues.update({...repo,issue_number:open.number,body});
    else await github.rest.issues.create({...repo,title:title+' / '+scope,body});
  }else if(open){
    await github.rest.issues.createComment({...repo,issue_number:open.number,body:body+'\n\nRecovered'});
    await github.rest.issues.update({...repo,issue_number:open.number,state:'closed'});
  }
}

async function check({github,context,core},watch=false){
  if(context.ref!=='refs/heads/main') throw Error('Only main may report incidents');
  const repo=context.repo,now=Date.now();
  let snapshot,runs,deployment=process.env.DEPLOY;
  const errors=[];
  try{snapshot=JSON.parse(require('node:fs').readFileSync('data.json','utf8'));}
  catch{errors.push('Unreadable snapshot');}
  if(watch){
    try{
      const res=await github.rest.actions.listWorkflowRuns({...repo,workflow_id:'daily.yml',branch:'main',event:'schedule',per_page:30});
      runs=res.data.workflow_runs;
      const {data:[latest]}=await github.rest.repos.listDeployments({...repo,environment:'github-pages',per_page:1});
      if(!latest || day(Date.parse(latest.created_at))!==day(now)) deployment='missing today';
      else {
        const {data:[state]}=await github.rest.repos.listDeploymentStatuses({...repo,deployment_id:latest.id,per_page:1});
        deployment=state?.state || 'unknown';
      }
    }catch{errors.push('Actions or deployment metadata unavailable');}
  }else if(process.env.UPDATE!=='success') errors.push('Update failed or cancelled');
  const {problems,notes}=assess(snapshot,now,runs,deployment);
  core.info(notes.join(', '));
  problems.push(...errors);
  // A delayed retry can still repair stale items. Defer new warnings while it is active.
  if(watch && notes.some(n=>/running|queued/.test(n)) && !errors.length) {
    core.info('Waiting for active rating workflow');
    return;
  }
  await notify(github,context,problems,now,'daily');
  if(problems.length) core.warning(problems.join(', '));
}
module.exports={check,notify,assess,ids};
