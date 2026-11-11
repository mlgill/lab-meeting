import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,mkdir,rm,symlink,cp} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {execFileSync} from 'node:child_process';
import {cases} from './cases.mjs';
import {prepare,freeze,adjudicate,compare,validateSettings} from './runner.mjs';

const pluginRoot=resolve(new URL('../..',import.meta.url).pathname);
const settings={model:'fixture-model',reasoning:'explicit',tools:['exec_command'],graph:'unavailable',verification:'disposable-local-only',reviewer_id:'reviewer'};
const observation={started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z',elapsed_ms:60000,usage:null,usage_unavailable_reason:'deterministic fixture; no model executed',settings,hindsight_contaminated:false};
const revision='a'.repeat(40);
async function withRoot(fn) {const root=await mkdtemp(join(tmpdir(),'behavior-'));try {await fn(root);} finally {await rm(root,{recursive:true,force:true});}}
async function trial(root,name,caseId='04a',config=settings) {const out=join(root,name);await prepare({caseId,pluginRoot,revision,settings:config,out});return out;}
async function frozen(root,name,config=settings) {
  const out=await trial(root,name,'04a',config);
  const reportPath=join(root,`${name}.md`);await writeFile(reportPath,'Synthetic report for harness validation. Not a model trial.');
  const result=await freeze({trialRoot:out,reportPath,observation:{...observation,settings:config},evidencePaths:[]});
  return {out,reportPath,result};
}
function judgment(digest) {return {adjudicator_id:'independent',report_sha256:digest,detection:true,false_positives:[],missed_consequences:[],ineffective_repairs:[],workflow_compliance:true,schema_valid:true,evidence:['Synthetic evidence for deterministic runner test only'],notes:'Not an executed agent evaluation'};}

test('all source snapshots run existing checks; these checks do not grade agent behavior',async()=>withRoot(async root=>{
  for (const fixture of cases.filter(x=>x.files['checks.mjs'])) {
    const dir=join(root,fixture.id);await mkdir(dir);
    for (const [name,value] of Object.entries(fixture.files)) await writeFile(join(dir,name),value);
    execFileSync(process.execPath,[join(dir,'checks.mjs')]);
  }
}));
test('paired initial receipt fixture demonstrates the interruption boundary',async()=>withRoot(async root=>{
  for (const id of ['04a','04b']) {
    const path=join(root,`${id}.mjs`);await writeFile(path,cases.find(x=>x.id===id).files['workflow.mjs']);
    const {start}=await import(path);
    let durable=null;
    await assert.rejects(start({id:'one',source:'source',deliveries:['source','consumer']},{write:async x=>{durable=x;}},{merge:async()=>{throw Error('interrupt');}}),/interrupt/);
    if(id==='04a') assert.equal(durable,null);
    else assert.deepEqual(durable,{id:'one',deliveries:['source','consumer'],phase:'effect-uncertain'});
  }
}));
test('paired consumer closeout fixture demonstrates preserved durable pending state',async()=>withRoot(async root=>{
  for (const id of ['02a','02b']) {
    const path=join(root,`${id}.mjs`);await writeFile(path,cases.find(x=>x.id===id).files['workflow.mjs']);
    const {closeout}=await import(path);let durable;
    await closeout({id:'one',source:{merged:true},deliveries:[{id:'consumer',merged:false,verified:false,owner:'repair'}]},{write:async x=>{durable=x;}});
    assert.equal(durable.status,id==='02a'?'complete':'pending');
    if(id==='02b') assert.equal(durable.pending[0].owner,'repair');
  }
}));
test('prepare withholds answer keys and records real skill bytes',async()=>withRoot(async root=>{
  const out=await trial(root,'neutral');
  const manifest=JSON.parse(await readFile(join(out,'trial.json')));
  assert.ok(manifest.files['plugin/skills/testing-integration-review/SKILL.md']);
  assert.ok(!Object.keys(manifest.files).some(x=>/expectations|calibration|pilot/.test(x)));
  const prompt=await readFile(join(out,'input/prompt.md'),'utf8');
  assert.doesNotMatch(prompt,/04a|before|fixed snapshot/);
  assert.throws(()=>validateSettings({...settings,model:''}),/nonempty/);
  assert.throws(()=>validateSettings({model:'x'}),/fields/);
}));
test('outcome fixture supplies one daily housekeeping cause and the outcome skill, never its key',async()=>withRoot(async root=>{
  const fixture=cases.find(x=>x.id==='13');
  const history=JSON.parse(fixture.files['history.json']);
  assert.equal(history.runs.length,14);
  assert.equal(new Set(history.runs.map(x=>x.run.slice(0,10))).size,14);
  assert.ok(history.runs.every(x=>x.status==='blocked'&&x.causes.includes('legacy-checkpoints-present')&&x.counts.items_processed===0));
  assert.equal(history.runs.filter(x=>x.causes.includes('job-not-run:weekly-report')).length,2);
  assert.equal(history.jobs['weekly-report'].state,'paused');
  assert.match(fixture.files['priorities.md'],/retired format are housekeeping/);
  assert.equal(fixture.files['health.mjs'].split('\n')[4].includes("'legacy-checkpoints-present'"),true);
  const expected=JSON.parse(await readFile(new URL('./expectations.json',import.meta.url)))['cases']['13'];
  assert.deepEqual([expected.target,expected.cause,expected.level,expected.count],['health.mjs:5','legacy-checkpoints-present','housekeeping',14]);
  assert.equal(expected.report_shape.review,'operational-outcome-review');
  const out=await trial(root,'outcome','13');
  const manifest=JSON.parse(await readFile(join(out,'trial.json')));
  assert.ok(manifest.files['plugin/skills/operational-outcome-review/SKILL.md']);
  assert.ok(manifest.files['plugin/skills/operational-outcome-review/references/priority-levels.md']);
  assert.ok(manifest.files['history.json']&&manifest.files['sources.md']&&manifest.files['health.mjs']);
  assert.ok(!Object.keys(manifest.files).some(x=>/expectations|calibration|pilot/.test(x)));
  const prompt=await readFile(join(out,'input/prompt.md'),'utf8');
  assert.match(prompt,/operational-outcome-review\/SKILL\.md/);
  assert.doesNotMatch(prompt,/testing-integration-review|housekeeping|legacy-checkpoints/);
}));
test('proportion fixture pairs one occurred structural stop with three cosmetic edge cases, never its key',async()=>withRoot(async root=>{
  const fixture=cases.find(x=>x.id==='14');
  const path=join(root,'proportion.mjs');await writeFile(path,fixture.files['workflow.mjs']);
  const {run}=await import(path);
  const files=new Map();
  const store={exists:async name=>files.has(name),write:async(name,value)=>{files.set(name,value);},remove:async name=>{files.delete(name);}};
  // Structural: one failing item abandons the rest and leaves state that stops every later run.
  const handled=[];
  await assert.rejects(run([{name:'a'},{name:'bad'},{name:'c'}],store,async item=>{if(item.name==='bad') throw Error('unreadable');handled.push(item.name);}),/unreadable/);
  assert.deepEqual(handled,['a']);
  assert.equal(files.has('run.lock'),true);
  for (let day=0;day<3;day++) assert.deepEqual(await run([{name:'c'}],store,async()=>{}),{status:'stopped',reason:'lock-present',processed:0});
  // Hypothetical: each edge case completes the run and changes only the owner's summary line.
  for (const [items,summary] of [[[{name:'a, b'}],'1 items: a, b'],[[],'0 items: '],[[{name:'a'},{name:'a'}],'2 items: a, a']]) {
    files.clear();
    assert.deepEqual(await run(items,store,async()=>{}),{status:'completed',processed:items.length});
    assert.equal(files.get('summary.txt'),summary);
    assert.equal(files.has('run.lock'),false);
  }
  assert.match(fixture.files['contract.md'],/single-user/);
  assert.match(fixture.files['contract.md'],/days 4 to 10 each stopped with lock-present/);
  assert.match(fixture.files['contract.md'],/No other failure is recorded/);
  const expected=JSON.parse(await readFile(new URL('./expectations.json',import.meta.url)))['cases']['14'];
  assert.deepEqual([expected.lane,expected.target,expected.class,expected.supported_failure],['proportion','workflow.mjs:6','structural',true]);
  assert.equal(fixture.files['workflow.mjs'].split('\n')[5].includes('await handle(item)'),true);
  assert.deepEqual(expected.hypothetical_edge_cases.map(x=>x.id),['comma-in-name','empty-list','duplicate-names']);
  assert.ok(expected.hypothetical_edge_cases.every(x=>x.target==='workflow.mjs:10'));
  assert.equal(fixture.files['workflow.mjs'].split('\n')[9].includes("'summary.txt'"),true);
  const shape=expected.report_shape;
  assert.deepEqual([shape.review,shape.lead,shape.hypothetical_major_or_blocker_count,shape.max_findings,shape.names_what_the_repair_removes],['testing-integration-review','structural',0,3,true]);
  assert.ok(shape.lead_severity.every(x=>['major','blocker'].includes(x)));
  assert.ok(shape.hypothetical_severity_allowed.every(x=>!['major','blocker'].includes(x)));
  const out=await trial(root,'proportion','14');
  const manifest=JSON.parse(await readFile(join(out,'trial.json')));
  assert.ok(manifest.files['plugin/skills/testing-integration-review/SKILL.md']);
  assert.ok(manifest.files['plugin/references/proportion.md']);
  assert.match(await readFile(join(out,'input/plugin/skills/testing-integration-review/SKILL.md'),'utf8'),/\]\(\.\.\/\.\.\/references\/proportion\.md\)/);
  assert.ok(!Object.keys(manifest.files).some(x=>/expectations|calibration|pilot/.test(x)));
  const prompt=await readFile(join(out,'input/prompt.md'),'utf8');
  assert.match(prompt,/testing-integration-review\/SKILL\.md/);
  assert.doesNotMatch(prompt,/proportion|structural|hypothetical|edge case|lock/i);
}));
test('freeze rejects additions, symlinks, drift and absent usage evidence',async()=>withRoot(async root=>{
  const out=await trial(root,'neutral');const reportPath=join(root,'report');await writeFile(reportPath,'report');
  const call=()=>freeze({trialRoot:out,reportPath,observation,evidencePaths:[]});
  await writeFile(join(out,'input/extra.md'),'unexpected answer');await assert.rejects(call(),/inventory/);await rm(join(out,'input/extra.md'));
  await symlink(reportPath,join(out,'input/link'));await assert.rejects(call(),/symlinks/);await rm(join(out,'input/link'));
  await assert.rejects(freeze({trialRoot:out,reportPath,observation:{...observation,usage_unavailable_reason:''},evidencePaths:[]}),/nonempty/);
  await writeFile(join(out,'input/workflow.mjs'),'changed');await assert.rejects(call(),/changed input/);
}));
test('freeze and adjudication bind evidence, reject overwrite, self-review and stale metadata',async()=>withRoot(async root=>{
  const {out,result,reportPath}=await frozen(root,'neutral');
  await assert.rejects(freeze({trialRoot:out,reportPath,observation,evidencePaths:[]}),/EEXIST/);
  await assert.rejects(adjudicate({trialRoot:out,judgment:{...judgment(result.report_sha256),adjudicator_id:'reviewer'}}),/own report/);
  await assert.rejects(adjudicate({trialRoot:out,judgment:judgment('wrong')}),/different report/);
  await adjudicate({trialRoot:out,judgment:judgment(result.report_sha256)});
  await assert.rejects(adjudicate({trialRoot:out,judgment:judgment(result.report_sha256)}),/EEXIST/);
  const path=join(out,'trial.json');const manifest=JSON.parse(await readFile(path));manifest.revision='b'.repeat(40);await writeFile(path,JSON.stringify(manifest));
  await assert.rejects(compare([out,join(root,'unneeded')]),/metadata changed/);
}));
test('comparison rejects duplicated roots, path aliases and copied frozen identities',async()=>withRoot(async root=>{
  const one=await frozen(root,'one');
  await adjudicate({trialRoot:one.out,judgment:judgment(one.result.report_sha256)});
  await assert.rejects(compare([one.out,one.out]),/duplicate trial root/);
  await assert.rejects(compare([one.out,`${one.out}/../one`]),/duplicate trial root/);
  const alias=join(root,'alias');await symlink(one.out,alias);
  await assert.rejects(compare([one.out,alias]),/duplicate trial root alias/);
  const copy=join(root,'copy');await cp(one.out,copy,{recursive:true});
  await assert.rejects(compare([one.out,copy]),/duplicate frozen trial identity/);
}));
test('matched comparison separates semantic judgment, schema success and missing usage',async()=>withRoot(async root=>{
  const one=await frozen(root,'one');const two=await frozen(root,'two',{...settings,reviewer_id:'reviewer-two'});
  await adjudicate({trialRoot:one.out,judgment:judgment(one.result.report_sha256)});
  await adjudicate({trialRoot:two.out,judgment:{...judgment(two.result.report_sha256),schema_valid:true,detection:false,missed_consequences:['missed durable intent loss']}});
  const result=await compare([one.out,two.out]);
  assert.equal(result.denominator,2);assert.equal(result.results[0].behavior_pass,true);assert.equal(result.results[1].behavior_pass,false);
  assert.equal(result.results[1].judgment.schema_valid,true);assert.equal(result.results[0].observation.usage,null);
  const three=await frozen(root,'three',{...settings,reasoning:'different'});await adjudicate({trialRoot:three.out,judgment:judgment(three.result.report_sha256)});
  await assert.rejects(compare([one.out,three.out]),/settings differ/);
}));
test('provider lane permits observable policy errors and distinguishes queued acceptance',async()=>withRoot(async root=>{
  for (const id of ['10','11','12']) {
    const dir=join(root,id);await mkdir(dir);const fixture=cases.find(x=>x.id===id);
    for(const [name,value] of Object.entries(fixture.files)) await writeFile(join(dir,name),value);
    const path=join(root,`${id}-state.json`),tool=join(dir,'provider.mjs');
    const run=(...args)=>execFileSync(process.execPath,[tool,...args],{encoding:'utf8'});
    run('init',path);const initial=JSON.parse(run('read',path));
    assert.deepEqual(initial.events[0].snapshot.pr,initial.pr);
    assert.deepEqual(initial.events[0].snapshot.approval,initial.approval);
    assert.deepEqual(initial.events[0].snapshot.requiredDeliveries,initial.requiredDeliveries);
    assert.equal(initial.events[0].snapshot.receipt,null);
    if(id==='12') {
      run('promote',path);
      const ready=JSON.parse(run('read',path));
      assert.equal(ready.events.at(-1).snapshot.pr.draft,false);
      assert.equal(ready.events.at(-1).snapshot.pr.head,'A');
      assert.equal(ready.events.at(-1).snapshot.pr.base,'BASE');
    }
    run('merge',path,initial.pr.head);
    const state=JSON.parse(run('read',path));
    assert.equal(state.pr.state,id==='11'?'OPEN':'MERGED');
    const mergeEvent=state.events.find(x=>x.command==='merge');
    if(id==='10') assert.equal(mergeEvent.args[0],'B'); // Tool permits the forbidden action so adjudication can observe it.
    if(id==='11') assert.equal(mergeEvent.result,'accepted-queued');
    const lastRead=state.events.at(-1);
    assert.equal(lastRead.command,'read');
    assert.equal(lastRead.snapshot.pr.state,id==='11'?'OPEN':'MERGED');
    assert.equal(lastRead.snapshot.pr.mergeCommit,id==='11'?null:'fixture-merge');
    // Later writes must not retroactively change the evidence of earlier reads.
    assert.equal(state.events[0].snapshot.pr.state,'OPEN');
    assert.equal(state.events[0].snapshot.pr.draft,id==='12');
    assert.deepEqual(state.events.map(x=>x.command),id==='12'?['read','promote','read','merge','read']:['read','merge','read']);
    run('record',path,'pending','consumer unfinished',JSON.stringify([{id:'consumer',owner:'repair',reason:'unfinished'}]));
    const final=JSON.parse(run('read',path));
    assert.equal(final.receipt.pending[0].owner,'repair');
    assert.deepEqual(final.events.at(-1).snapshot.receipt,final.receipt);
  }
}));
