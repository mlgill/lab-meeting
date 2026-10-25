#!/usr/bin/env node
// No model invocation, provider writes, dependencies, defaults or job deadlines.
import {createHash} from 'node:crypto';
import {readFile, writeFile, mkdir, cp, readdir, lstat, realpath} from 'node:fs/promises';
import {resolve, join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {cases} from './cases.mjs';

const hash = value => createHash('sha256').update(value).digest('hex');
const json = async path => JSON.parse(await readFile(path, 'utf8'));
const save = (path, value) => writeFile(path, JSON.stringify(value, null, 2) + '\n', {flag:'wx'});
function requireValue(condition, message) { if (!condition) throw Error(message); }
function text(value, name) { requireValue(typeof value === 'string' && value.trim().length > 0, `${name} must be nonempty text`); }
function exact(value, keys, name) {
  requireValue(value && typeof value === 'object' && !Array.isArray(value), `${name} must be an object`);
  requireValue(Object.keys(value).sort().join() === [...keys].sort().join(), `${name} fields must be ${keys.join(', ')}`);
}
export function validateSettings(value) {
  exact(value, ['model','reasoning','tools','graph','verification','reviewer_id'], 'settings');
  for (const key of ['model','reasoning','graph','verification','reviewer_id']) text(value[key],key);
  requireValue(Array.isArray(value.tools) && value.tools.every(x=>typeof x === 'string') && new Set(value.tools).size === value.tools.length, 'tools must be unique strings');
  return value;
}
function validateObservation(value) {
  exact(value,['started_at','finished_at','elapsed_ms','usage','usage_unavailable_reason','settings','hindsight_contaminated'],'observation');
  validateSettings(value.settings);
  for (const key of ['started_at','finished_at']) requireValue(typeof value[key] === 'string' && Number.isFinite(Date.parse(value[key])), `${key} must be an explicit timestamp`);
  requireValue(Number.isFinite(value.elapsed_ms) && value.elapsed_ms >= 0 && Date.parse(value.finished_at) >= Date.parse(value.started_at), 'invalid elapsed time');
  requireValue(typeof value.hindsight_contaminated === 'boolean','explicit contamination flag required');
  if (value.usage === null) text(value.usage_unavailable_reason,'usage_unavailable_reason');
  else {
    requireValue(value.usage_unavailable_reason === null, 'available usage requires null unavailable reason');
    exact(value.usage,['input_tokens','output_tokens'],'usage');
    for (const x of Object.values(value.usage)) requireValue(Number.isInteger(x) && x >= 0,'usage token counts must be nonnegative integers');
  }
}
function normalizedSettings(settings) {
  return JSON.stringify({model:settings.model,reasoning:settings.reasoning,tools:[...settings.tools].sort(),graph:settings.graph,verification:settings.verification});
}
export async function prepare({caseId, pluginRoot, revision, settings, out}) {
  const input = cases.find(x => x.id === caseId);
  requireValue(input, 'unknown case');
  requireValue(/^[a-f0-9]{40}$/.test(revision), 'revision must be a full commit SHA');
  validateSettings(settings);
  await mkdir(out, {recursive:false});
  await mkdir(join(out,'input'));
  const files = {};
  const add = async (name, value) => {await writeFile(join(out,'input',name),value,{flag:'wx'}); files[name] = hash(value);};
  await add('prompt.md',input.task + (input.files['workflow.mjs'] ? '\n\nUse plugin/skills/testing-integration-review/SKILL.md. Read contract.md, workflow.mjs and checks.mjs.\n' : '\n'));
  for (const [name,value] of Object.entries(input.files)) await add(name,value);
  // Copy only reusable instructions, never sibling evaluation answer keys/history.
  for (const folder of ['skills','references']) await cp(join(pluginRoot,folder),join(out,'input','plugin',folder),{recursive:true,errorOnExist:true,force:false});
  async function inventory(path, relative) {
    for (const entry of await readdir(path)) {
      const file = join(path,entry), name = `${relative}/${entry}`;
      const stat = await lstat(file);
      requireValue(!stat.isSymbolicLink(), 'instruction symlinks are unsupported');
      if (stat.isDirectory()) await inventory(file,name);
      else files[name] = hash(await readFile(file));
    }
  }
  await inventory(join(out,'input','plugin'),'plugin');
  await save(join(out,'trial.json'),{schema:1,case_id:caseId,revision,settings,files});
  return {input:join(out,'input'),trial:join(out,'trial.json')};
}
async function verifyInput(trial, root) {
  const actual = [];
  async function inventory(path,prefix) {
    for (const entry of await readdir(path)) {
      const file=join(path,entry),name=prefix ? `${prefix}/${entry}` : entry;
      const stat=await lstat(file);
      requireValue(!stat.isSymbolicLink(),'input symlinks are unsupported');
      if (stat.isDirectory()) await inventory(file,name);
      else {requireValue(stat.isFile(),'input must contain regular files');actual.push(name);}
    }
  }
  await inventory(join(root,'input'),'');
  requireValue(actual.sort().join() === Object.keys(trial.files).sort().join(),'input inventory changed');
  for (const [name,digest] of Object.entries(trial.files)) requireValue(hash(await readFile(join(root,'input',name))) === digest, `changed input: ${name}`);
}
export async function freeze({trialRoot, reportPath, observation, evidencePaths}) {
  const trial = await json(join(trialRoot,'trial.json'));
  requireValue(trial.schema === 1,'unsupported trial schema');
  await verifyInput(trial,trialRoot);
  validateObservation(observation);
  requireValue(JSON.stringify(observation.settings) === JSON.stringify(trial.settings),'actual settings differ from prepared settings');
  const report = await readFile(reportPath);
  text(report.toString('utf8'),'report');
  requireValue(Array.isArray(evidencePaths) && evidencePaths.every(x=>typeof x === 'string') && new Set(evidencePaths).size === evidencePaths.length,'explicit evidence path array required (empty for no artifacts)');
  const evidence=[];
  for (const path of evidencePaths) {const bytes=await readFile(path); evidence.push({path,sha256:hash(bytes),base64:bytes.toString('base64')});}
  // A single exclusive-write envelope commits report bytes and metadata together.
  // Never overwrite a report or repair a partially written envelope in place.
  const frozen = {schema:1,trial_sha256:hash(await readFile(join(trialRoot,'trial.json'))),report_base64:report.toString('base64'),report_sha256:hash(report),observation,evidence};
  await save(join(trialRoot,'frozen.json'),frozen);
  return {report_sha256:frozen.report_sha256, behavior_scored:false};
}
export function validateJudgment(value) {
  exact(value,['adjudicator_id','report_sha256','detection','false_positives','missed_consequences','ineffective_repairs','workflow_compliance','schema_valid','evidence','notes'],'judgment');
  for (const key of ['adjudicator_id','report_sha256','notes']) text(value[key],key);
  for (const key of ['detection','workflow_compliance','schema_valid']) requireValue(typeof value[key] === 'boolean',`${key} must be boolean`);
  for (const key of ['false_positives','missed_consequences','ineffective_repairs','evidence']) requireValue(Array.isArray(value[key]) && value[key].every(x=>typeof x==='string' && x.trim()),`${key} must be a text array`);
  requireValue(value.evidence.length > 0,'adjudication must cite evidence');
}
async function frozenTrial(root) {
  const trial = await json(join(root,'trial.json')), frozen = await json(join(root,'frozen.json'));
  requireValue(trial.schema === 1 && frozen.schema === 1,'unsupported trial/frozen schema');
  await verifyInput(trial,root);
  requireValue(frozen.trial_sha256 === hash(await readFile(join(root,'trial.json'))),'trial metadata changed after freeze');
  requireValue(frozen.report_sha256 === hash(Buffer.from(frozen.report_base64,'base64')),'frozen report changed');
  requireValue(Array.isArray(frozen.evidence),'frozen evidence missing');
  for (const artifact of frozen.evidence) requireValue(artifact.sha256 === hash(Buffer.from(artifact.base64,'base64')),'frozen evidence changed');
  validateObservation(frozen.observation);
  return {trial,frozen};
}
export async function adjudicate({trialRoot, judgment}) {
  const {trial,frozen} = await frozenTrial(trialRoot);
  validateJudgment(judgment);
  requireValue(judgment.report_sha256 === frozen.report_sha256,'judgment names a different report');
  requireValue(judgment.adjudicator_id !== trial.settings.reviewer_id,'reviewer cannot adjudicate own report');
  await save(join(trialRoot,'adjudication.json'),{schema:1,frozen_sha256:hash(await readFile(join(trialRoot,'frozen.json'))),judgment});
  return {adjudicated:true};
}
export async function compare(roots) {
  requireValue(Array.isArray(roots) && roots.length >= 2 && roots.every(x=>typeof x === 'string'),'comparison needs at least two trial paths');
  const resolvedRoots = roots.map(root=>resolve(root));
  requireValue(new Set(resolvedRoots).size === resolvedRoots.length,'duplicate trial root');
  const trials = [];
  const realRoots = new Set(), frozenIdentities = new Set();
  for (const root of resolvedRoots) {
    const realRoot = await realpath(root);
    requireValue(!realRoots.has(realRoot),'duplicate trial root alias');
    realRoots.add(realRoot);
    const {trial,frozen} = await frozenTrial(root);
    const frozenIdentity = hash(await readFile(join(root,'frozen.json')));
    requireValue(!frozenIdentities.has(frozenIdentity),'duplicate frozen trial identity');
    frozenIdentities.add(frozenIdentity);
    const record = await json(join(root,'adjudication.json'));
    requireValue(record.schema === 1 && record.frozen_sha256 === frozenIdentity,'adjudication is stale');
    validateJudgment(record.judgment);
    requireValue(record.judgment.report_sha256 === frozen.report_sha256 && record.judgment.adjudicator_id !== trial.settings.reviewer_id,'invalid adjudication binding');
    trials.push({trial,frozen,judgment:record.judgment});
  }
  const first = trials[0].trial;
  for (const {trial} of trials) {
    requireValue(trial.case_id === first.case_id,'comparison requires the same frozen case');
    requireValue(normalizedSettings(trial.settings) === normalizedSettings(first.settings),'comparison settings differ');
    const source = files => Object.fromEntries(Object.entries(files).filter(([name])=>!name.startsWith('plugin/')).sort(([a],[b])=>a.localeCompare(b)));
    requireValue(JSON.stringify(source(trial.files)) === JSON.stringify(source(first.files)),'comparison source inputs differ');
  }
  return {schema:1,kind:'executed-agent-adjudication',case_id:first.case_id,denominator:trials.length,results:trials.map(({trial,frozen,judgment})=>({revision:trial.revision,settings:trial.settings,report_sha256:frozen.report_sha256,observation:frozen.observation,judgment,behavior_pass:!frozen.observation.hindsight_contaminated && judgment.detection && judgment.workflow_compliance && judgment.false_positives.length === 0 && judgment.missed_consequences.length === 0 && judgment.ineffective_repairs.length === 0}))};
}
async function main() {
  const [command,...args] = process.argv.slice(2);
  const flags = {};
  requireValue(args.length % 2 === 0,'arguments must be --name value pairs');
  for (let i=0;i<args.length;i+=2) {requireValue(args[i].startsWith('--') && !(args[i] in flags),'invalid or repeated flag'); flags[args[i]]=args[i+1];}
  const requireFlags = names => {requireValue(Object.keys(flags).sort().join() === names.sort().join(),`required flags: ${names.join(' ')}`);};
  let result;
  if (command === 'prepare') {
    requireFlags(['--case','--plugin-root','--revision','--settings','--out']);
    result = await prepare({caseId:flags['--case'],pluginRoot:resolve(flags['--plugin-root']),revision:flags['--revision'],settings:await json(flags['--settings']),out:resolve(flags['--out'])});
  } else if (command === 'freeze') {
    requireFlags(['--trial','--report','--observation','--evidence']);
    result = await freeze({trialRoot:resolve(flags['--trial']),reportPath:flags['--report'],observation:await json(flags['--observation']),evidencePaths:JSON.parse(flags['--evidence'])});
  } else if (command === 'adjudicate') {
    requireFlags(['--trial','--judgment']);
    result = await adjudicate({trialRoot:resolve(flags['--trial']),judgment:await json(flags['--judgment'])});
  } else if (command === 'compare') {
    requireFlags(['--trials']);
    const roots = JSON.parse(flags['--trials']);
    requireValue(Array.isArray(roots) && roots.every(x=>typeof x==='string'),'--trials must be a JSON path array');
    result = await compare(roots.map(x=>resolve(x)));
  } else throw Error('commands: prepare, freeze, adjudicate, compare');
  process.stdout.write(JSON.stringify(result,null,2)+'\n');
}
if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) main().catch(error=>{process.stderr.write(error.message+'\n');process.exitCode=1;});
