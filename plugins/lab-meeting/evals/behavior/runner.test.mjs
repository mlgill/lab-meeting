import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,mkdir,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {cases} from './cases.mjs';
import {prepare,freeze,adjudicate,compare} from './runner.mjs';

const pluginRoot=resolve(fileURLToPath(new URL('../..',import.meta.url)));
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
test('prepare gives every case the real skill files and never the answer keys',async()=>withRoot(async root=>{
  for (const fixture of cases) {
    const out=await trial(root,`case-${fixture.id}`,fixture.id);
    const manifest=JSON.parse(await readFile(join(out,'trial.json')));
    assert.ok(Object.keys(manifest.files).some(x=>/^plugin\/skills\/[^/]+\/SKILL\.md$/.test(x)),fixture.id);
    assert.ok(!Object.keys(manifest.files).some(x=>/expectations|calibration|pilot|results/.test(x)),fixture.id);
  }
  // The prompt names neither the case nor which snapshot of a pair it is.
  assert.doesNotMatch(await readFile(join(root,'case-04a','input/prompt.md'),'utf8'),/04a|before|fixed snapshot/);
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
