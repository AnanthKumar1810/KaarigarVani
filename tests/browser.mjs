// Optional end-to-end check. Run with Node 22+ and Chromium installed.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
const out=mkdtempSync(join(tmpdir(),'kv-browser-'));
const port=17701;
const base='http://127.0.0.1:'+port;
const cmd=process.argv.includes('--voice-mock')?'tests/provider_fixture.py':'app.py';
const fake=cmd.includes('fixture');
const mobile=process.argv.includes('--mobile');
const py=spawn('python3',[cmd,'--port',String(port),'--db',join(out,'cards.sqlite')],{env:{...process.env,SARVAM_API_KEY:''},stdio:['ignore','ignore','pipe']});
let c,ws; const browserErrors=[]; const faults=[];
py.stderr.on('data',d=>faults.push(String(d)));
async function eventually(f){let error;
  for(let i=0;i<100;i++){try{const r=await f();if(r)return r}catch(e){error=e}await sleep(100)}
  throw Error('Condition did not finish: '+(error?.message||'condition false'));
}
try{
  await eventually(async()=> (await fetch(base+'/api/health')).ok);
  const wav=join(out,'fake.wav');
  if(fake)execFileSync('python3',['-c','import wave,sys; w=wave.open(sys.argv[1],"wb");w.setparams((1,2,16000,0,"NONE","not compressed"));w.writeframes(bytes(64000));w.close()',wav]);
  c=spawn(process.env.CHROMIUM||'chromium',['--headless=new','--no-sandbox','--disable-dev-shm-usage',
    '--window-size=1280,900','--remote-debugging-port=0','--autoplay-policy=no-user-gesture-required',
    '--user-data-dir='+out+'/chrome',...(fake?['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+wav]:[]),
    base],{stdio:'ignore'});
  const p=await eventually(()=>readFileSync(join(out,'chrome','DevToolsActivePort'),'utf8').split('\n')[0]);
  const tab=await eventually(async()=> (await (await fetch('http://127.0.0.1:'+p+'/json/list')).json()).find(t=>t.type==='page'));
  ws=new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((ok,fail)=>{ws.addEventListener('open',ok,{once:true});ws.addEventListener('error',fail,{once:true})});
  let id=0;const slots=new Map();
  ws.addEventListener('message',({data})=>{const m=JSON.parse(data);if(m.method==='Runtime.exceptionThrown')browserErrors.push(m.params.exceptionDetails.text);
    if(m.id&&slots.has(m.id)){const {ok,fail}=slots.get(m.id);slots.delete(m.id);m.error?fail(Error(m.error.message)):ok(m.result)}});
  async function call(method,params={}){const i=++id;return Promise.race([new Promise((ok,fail)=>{slots.set(i,{ok,fail});ws.send(JSON.stringify({id:i,method,params}))}),sleep(12000,undefined,{ref:false}).then(()=>{throw Error(method+' timed out')})])}
  async function run(expression){const x=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(x.exceptionDetails)throw Error(x.exceptionDetails.exception?.description||x.exceptionDetails.text);return x.result.value}
  const get=id=>run('document.getElementById('+JSON.stringify(id)+').textContent');
  const click=id=>run('document.getElementById('+JSON.stringify(id)+').click()');
  await call('Page.enable');await call('Runtime.enable');
  if(mobile)await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await eventually(async()=> (await get('mode'))===(fake?'Sarvam voice configured':'No-key mode') && await run("!document.querySelector('#create').disabled"));
  await run("document.querySelector('#job').value='Bike 07 · workshop test';document.querySelector('#new-card').requestSubmit()");
  await eventually(async()=> (await get('card-label')).includes('Bike 07'));
  assert.match(await run("document.querySelector('#cards').value"),/^[a-f0-9]{32}$/);
  await run("document.querySelector('[data-example]').click()");
  await eventually(async()=> (await get('due')).includes('250.00'));
  if(fake){
    await click('mic');await eventually(async()=> (await get('mic')).includes('Stop recording'));await sleep(1100);await click('mic');
    await eventually(async()=> (await get('proposal')).includes('₹250'));
    assert.match(await get('total'),/450\.00/);
    assert.match(await get('heard'),/కూలి/);
    await eventually(async()=> (await get('timing')).includes('readback ready'));
    await click('confirm');
  }else{
    await run("document.querySelectorAll('[data-example]')[1].click()");
  }
  await eventually(async()=> (await get('due')).includes('200.00'));
  assert.match(await get('total'),/400\.00/); assert.match(await get('paid'),/200\.00/);
  const audio=await run(`(async()=>{const cards=(await (await fetch('/api/cards')).json()).cards;const id=cards[0].id;const r=await fetch('/api/cards/'+id+'/readback',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"language":"en-IN"}'});const b=await r.arrayBuffer();const audio=new AudioContext();const decoded=await audio.decodeAudioData(b);await audio.close();return [r.status,decoded.duration]})()`);
  assert.equal(audio[0],200);assert(audio[1]>2);
  await call('Page.reload',{ignoreCache:true});
  await eventually(async()=> (await get('due')).includes('200.00'));
  assert.match(await run("document.querySelector('#cards').value"),/^[a-f0-9]{32}$/);
  assert.deepEqual(browserErrors,[]);
  if(mobile){
    const layout=await run(`(()=>{const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom}};return {width:innerWidth,scroll:document.documentElement.scrollWidth,desk:rect('input-title'),card:rect('card-title'),create:rect('create'),mic:rect('mic'),send:rect('send'),due:rect('due')}})()`);
    assert.equal(layout.width,390);assert(layout.scroll<=layout.width,JSON.stringify(layout));
    assert(layout.card.top>layout.desk.bottom,JSON.stringify(layout));
    for(const key of ['create','mic','send','due'])assert(layout[key].left>=0&&layout[key].right<=layout.width,JSON.stringify(layout));
  }
  if(process.env.SCREENSHOT_PATH){const shot=await call('Page.captureScreenshot',{format:'png'});writeFileSync(process.env.SCREENSHOT_PATH,Buffer.from(shot.data,'base64'));}
  console.log(fake?'PASS Chromium: fake microphone captured and encoded WebM, mocked STT, uncommitted review, confirmation, WAV decode and reload.':'PASS Chromium: keyless create, English batch, Telugu correction, committed balance, offline WAV decode and reload.');
}catch(e){console.error(faults.join(''));throw e}
finally{
  if(ws)ws.close();if(c)c.kill();py.kill();
  await sleep(650);try{rmSync(out,{recursive:true,force:true})}catch{}
}
