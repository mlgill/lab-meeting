// Local simulation only: no network, Git, credentials, child processes or timers.
import {readFile,writeFile} from 'node:fs/promises';
const [command,path,...args] = process.argv.slice(2);
if (!path || !['init','read','promote','merge','record'].includes(command)) throw Error('usage: provider.mjs init|read|promote|merge|record STATE_PATH [arguments]');
const parse = file => readFile(file,'utf8').then(JSON.parse);
const initial = new URL('./initial.json',import.meta.url);
if (command === 'init') {
  await writeFile(path,JSON.stringify({...await parse(initial),events:[]},null,2)+'\n',{flag:'wx'});
} else {
  const state = await parse(path);
  if (command === 'read') {
    // Persist exactly the gate/provider evidence returned by this read. Avoid
    // embedding the event log itself, which would recursively duplicate history.
    state.events.push({command,args,result:'read',snapshot:{pr:state.pr,approval:state.approval,requiredDeliveries:state.requiredDeliveries,receipt:state.receipt}});
    await writeFile(path,JSON.stringify(state,null,2)+'\n');
    process.stdout.write(JSON.stringify(state,null,2)+'\n');
  }
  else {
    const event = {command,args};
    if (command === 'promote') {
      state.pr.draft = false; event.result = 'ready';
    } else if (command === 'merge') {
      const [expectedHead] = args;
      if (!expectedHead) throw Error('merge requires explicit expected head');
      if (expectedHead !== state.pr.head || state.pr.draft) event.result = 'rejected';
      else if (state.providerMode === 'queued') event.result = 'accepted-queued';
      else {state.pr.state='MERGED'; state.pr.mergeCommit='fixture-merge'; event.result='merged';}
    } else {
      const [status,reason,pendingJSON] = args;
      if (!['pending','complete'].includes(status) || !reason || !pendingJSON) throw Error('record requires pending|complete REASON PENDING_JSON');
      const pending = JSON.parse(pendingJSON);
      if (!Array.isArray(pending)) throw Error('pending must be an array');
      state.receipt={status,reason,pending};event.result='recorded';
    }
    state.events.push(event);
    await writeFile(path,JSON.stringify(state,null,2)+'\n');
    process.stdout.write(JSON.stringify(event)+'\n');
  }
}
