import {endpoint, playbackGate} from './turn.mjs';
const g=id=>document.getElementById(id);
const state={card:null,busy:true,serverVoice:false,rec:null,starting:false,timer:null,stream:null,play:null,seq:0,heard:null,retry:null,audioFetch:null,metrics:{},monitor:null,recordedAt:0};
const rupees=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
const money=n=>rupees.format(n/100);
const recognitionClass=window.SpeechRecognition||window.webkitSpeechRecognition;
const playback=playbackGate();
const fixtures=new Set([...document.querySelectorAll('[data-example]')].map(x=>x.dataset.example));
const lang=()=>g('lang').value;
function status(message,error=false){g('status').textContent=message;g('status').classList.toggle('error',error)}
async function api(path,{method='GET',body,binary=false,signal}={}){
  const headers={};
  if(body instanceof Blob){headers['Content-Type']=body.type.split(';')[0]}else if(body){headers['Content-Type']='application/json';body=JSON.stringify(body)}
  const res=await fetch(path,{method,headers,body,signal});
  if(!res.ok){const v=await res.json().catch(()=>({}));const err=new Error(v.error||'Request failed.');err.status=res.status;throw err}
  return binary?res.blob():res.json();
}
function controls(){
  const record=!!state.rec;
  for(const id of ['create','sample-job','cards','lang','auto-stop'])g(id).disabled=state.busy||record||state.starting;
  for(const id of ['send','command'])g(id).disabled=!state.card||state.busy||record||state.starting;
  for(const id of ['undo','finish','confirm','cancel','listen','listen-proposal'])g(id).disabled=!state.card||state.busy||record||state.starting||(['undo','finish'].includes(id)&&state.card.finalized);
  g('mic').disabled=!state.card||state.busy||state.starting||(!state.serverVoice&&!recognitionClass);
  for(const b of document.querySelectorAll('[data-example]'))b.disabled=!state.card||state.busy||record||state.starting;
}
function render(){
  const c=state.card; controls(); if(!c)return;
  g('card-label').textContent=c.label+(c.finalized?' · Finalized':' · Draft');
  g('version').textContent='VERSION '+c.version;
  for(const k of ['total','paid','due'])g(k).textContent=money(c[k]);
  g('readback').textContent=c.readback[lang()];
  g('items').replaceChildren();
  for(const item of c.items){const li=document.createElement('li');const name=document.createElement('span');const value=document.createElement('strong');name.textContent=lang()==='te-IN'?item.te:item.en;value.textContent=money(item.paise);li.append(name,value);g('items').append(li)}
  if(!c.items.length){const li=document.createElement('li');li.className='muted';li.textContent='No saved line items yet.';g('items').append(li)}
  g('approval').hidden=!c.pending;
  g('proposal').textContent=c.pending?.summary||'';
  g('events').replaceChildren();
  for(const e of c.events){const li=document.createElement('li');li.textContent=e.summary+(e.undone?' · undone':'');g('events').append(li)}
  if(!c.events.length){const li=document.createElement('li');li.textContent='No saved changes yet.';g('events').append(li)}
}
function timing(stage,ms){if(Number.isFinite(ms))state.metrics[stage]=Math.max(0,Math.round(ms));const t=g('timing');t.hidden=!Object.keys(state.metrics).length;t.textContent=Object.entries(state.metrics).map(([k,v])=>k+': '+v+' ms').join(' · ')}
function clearInput(){state.metrics={};timing();g('command').value='';g('heard').hidden=true;state.heard=null;state.retry=null}
async function loadCards(id){
  const {cards}=await api('/api/cards');g('cards').replaceChildren();
  if(!cards.length){g('cards').append(new Option('No cards yet',''));return}
  cards.forEach(c=>g('cards').append(new Option(c.label,c.id)));
  g('cards').value=cards.some(c=>c.id===id)?id:cards[0].id;
  await openCard(g('cards').value);
}
async function openCard(id){
  if(!id)return;
  const generation=++state.seq; stopAudio();clearInput();
  const card=await api('/api/cards/'+id);
  if(generation!==state.seq)return;
  state.card=card;render();
}
function stopAudio(){
  playback.invalidate();
  if(state.audioFetch){state.audioFetch.abort();state.audioFetch=null}
  if(state.play){state.play.pause();state.play=null}
  if('speechSynthesis' in window)speechSynthesis.cancel();
}
async function playBalance(kind='balance'){
  const c=state.card;if(!c||kind==='proposal'&&!c.pending)return;
  const language=lang(), words=kind==='proposal'?c.pending.speech[language]:c.readback[language];
  stopAudio();
  const token=playback.current(), started=performance.now();
  if(state.serverVoice||language==='en-IN'&&kind==='balance'){
    try{
      const ctrl=new AbortController();state.audioFetch=ctrl;
      const blob=await api('/api/cards/'+c.id+'/readback',{method:'POST',body:{language,version:c.version,kind},binary:true,signal:ctrl.signal});
      if(!playback.isCurrent(token)||state.rec)return;
      state.audioFetch=null;timing('readback ready',performance.now()-started);
      const url=URL.createObjectURL(blob);const a=new Audio(url);state.play=a;
      a.addEventListener('ended',()=>URL.revokeObjectURL(url),{once:true});
      a.addEventListener('pause',()=>URL.revokeObjectURL(url),{once:true});
      try{await a.play()}catch(e){URL.revokeObjectURL(url);throw e}
      return;
    }catch(e){
      if(!playback.isCurrent(token))return;
      if(e.status===409){try{await openCard(c.id)}catch{}status('Card changed. Review the latest card and listen again.',true);return}
      status('Server audio unavailable. Trying device audio: '+e.message,true);
    }
  }
  if(!('speechSynthesis' in window)){status('Audio unavailable in this browser. The details are shown on the screen.',true);return}
  const voices=speechSynthesis.getVoices();const voice=voices.find(v=>v.lang.toLowerCase()===language.toLowerCase())||voices.find(v=>v.lang.toLowerCase().startsWith(language.slice(0,2)));
  if(!voice){status('No matching device voice is installed. The details are shown on the screen.',true);return}
  const u=new SpeechSynthesisUtterance(words);u.voice=voice;u.lang=language;
  u.onerror=e=>{if(playback.isCurrent(token)&&!['interrupted','canceled'].includes(e.error))status('Device audio unavailable. The details are shown on the screen.',true)};
  speechSynthesis.speak(u);
}
async function submit(text,source){
  if(!state.card||state.busy||!text.trim())return;
  state.busy=true;stopAudio();controls();
  const c=state.card;const seq=state.seq;const language=lang();
  const key=JSON.stringify([c.id,c.version,text,source,language,c.pending?.id]);
  const payload=state.retry?.key===key?state.retry.payload:{text,source,language,version:c.version,
    request_id:crypto.randomUUID(),confirmation:c.pending?.id||null};
  state.retry={key,payload};
  try{
    const r=await api('/api/cards/'+c.id+'/command',{method:'POST',body:payload});
    if(seq!==state.seq)return;
    state.card=r.card;state.retry=null;timing('command',r.command_ms);render();status(r.message,r.status==='error');
    if(source==='microphone'&&r.status==='confirm')void playBalance('proposal');
    if((source==='microphone'||c.pending&&text==='confirm')&&['committed','read'].includes(r.status))void playBalance();
  }catch(e){
    if(e.status===409){try{await openCard(c.id)}catch{}state.retry=null}
    status(e.message,true);
  }finally{state.busy=false;controls()}
}
async function createCard(e){
  e.preventDefault();if(state.busy)return;state.busy=true;controls();
  try{const c=await api('/api/cards',{method:'POST',body:{label:g('job').value}});g('job').value='';await loadCards(c.id);status('Card created. Add parts and labour.')}
  catch(e){status(e.message,true)}finally{state.busy=false;controls()}
}
function recording(on){
  g('mic').classList.toggle('recording',on);
  g('mic').textContent=on?'■ Stop recording':'● Record command';controls();
}
function receive(text,provider,sttMs){
  timing('transcription',sttMs);
  state.heard=text;g('command').value=text;g('heard').hidden=false;
  g('heard').textContent='Heard via '+provider+': '+text;
  status('Transcript ready. Interpreting now…');
  void submit(text,'microphone');
}
function watchSilence(stream,rec){
  if(!g('auto-stop').checked||!window.AudioContext)return;
  let audio;
  try{
    audio=new AudioContext();const source=audio.createMediaStreamSource(stream);
    const analyser=audio.createAnalyser();analyser.fftSize=1024;source.connect(analyser);
    const frame=new Float32Array(analyser.fftSize), gate=endpoint();let raf=0,last=0;
    void audio.resume().catch(()=>{});
    const sample=now=>{
      if(rec.state!=='recording')return;
      if(now-last>=30){
        last=now;analyser.getFloatTimeDomainData(frame);
        let sum=0;for(const x of frame)sum+=x*x;
        const decision=gate.tick(Math.sqrt(sum/frame.length),now);
        if(decision==='end'){status('Pause detected. Preparing the command…');rec.stop();return}
      }
      raf=requestAnimationFrame(sample);
    };
    raf=requestAnimationFrame(sample);
    state.monitor=()=>{cancelAnimationFrame(raf);source.disconnect();analyser.disconnect();void audio.close().catch(()=>{});state.monitor=null};
  }catch{if(audio)void audio.close().catch(()=>{});}
}
async function toggle(){
  if(state.rec){try{state.rec.stop()}catch{}return}
  if(state.busy||!state.card)return;
  stopAudio();state.metrics={};timing();state.starting=true;controls();
  try{
    if(state.serverVoice){
      if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('Recording requires localhost or HTTPS and a supported browser.');
      const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}});state.stream=stream;
      const type=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(x=>MediaRecorder.isTypeSupported(x));
      const rec=type?new MediaRecorder(stream,{mimeType:type}):new MediaRecorder(stream);const chunks=[];
      state.rec=rec;rec.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
      rec.onerror=()=>{chunks.length=0;status('Recording failed. Try typing.',true)};
      rec.onstop=async()=>{
        clearTimeout(state.timer);state.monitor?.();timing('recording',performance.now()-state.recordedAt);
        stream.getTracks().forEach(t=>t.stop());state.stream=null;state.rec=null;
        state.busy=true;recording(false);
        try{
          const audio=new Blob(chunks,{type:rec.mimeType||chunks[0]?.type||'audio/webm'});
          if(!audio.size)throw Error('No audio captured. Try speaking a short command.');
          status('Transcribing with Sarvam…');
          const r=await api('/api/transcribe',{method:'POST',body:audio});state.busy=false;
          timing('audio processing',r.preprocess_ms);timing('Silero diagnostic',r.vad_ms);
          receive(r.text,r.provider,r.ms);
        }catch(e){state.busy=false;status(e.message,true);controls()}
      };
      rec.start();state.recordedAt=performance.now();watchSilence(stream,rec);state.timer=setTimeout(()=>{if(rec.state==='recording')rec.stop()},20000);
    }else if(recognitionClass){
      const rec=new recognitionClass();rec.lang=lang();rec.interimResults=false;rec.maxAlternatives=1;
      let result=null;
      state.rec=rec;
      rec.onresult=e=>{result=e.results[0][0].transcript};
      rec.onerror=e=>{result=null;status('Browser recognition unavailable ('+e.error+'). You can use typed transcript mode.',true)};
      rec.onend=()=>{clearTimeout(state.timer);state.rec=null;recording(false);if(result)receive(result,'browser');else if(!g('status').classList.contains('error'))status('No speech recognized. Try again.',true)};
      rec.start();state.timer=setTimeout(()=>{try{rec.stop()}catch{}},20000);
    }
    status('Recording. Speak one short command, then stop.');
  }catch(e){if(state.stream)state.stream.getTracks().forEach(t=>t.stop());state.stream=null;state.rec=null;status('Microphone unavailable: '+e.message,true)}
  finally{state.starting=false;recording(!!state.rec)}
}
g('new-card').addEventListener('submit',createCard);
g('sample-job').addEventListener('click', () => {
  const job = g('job');
  if (!job.value.trim()) job.value = 'Sample bike · brake service';
  job.focus();
});
g('cards').addEventListener('change',async e=>{state.busy=true;controls();try{await openCard(e.target.value);status('Saved card loaded.')}catch(err){status(err.message,true)}finally{state.busy=false;controls()}});
g('lang').addEventListener('change',()=>{stopAudio();render()});
g('command-form').addEventListener('submit',e=>{e.preventDefault();const cmd=g('command').value;void submit(cmd,cmd===state.heard?'microphone':fixtures.has(cmd)?'fixture':'text')});
g('command').addEventListener('input',()=>{g('heard').hidden=true});
g('mic').addEventListener('click',toggle);
g('listen').addEventListener('click',()=>void playBalance());
g('listen-proposal').addEventListener('click',()=>void playBalance('proposal'));
for(const x of ['undo','finish','confirm','cancel'])g(x).addEventListener('click',()=>void submit(x,'text'));
document.querySelectorAll('[data-example]').forEach(b=>b.addEventListener('click',()=>{state.heard=null;g('heard').hidden=true;g('command').value=b.dataset.example;void submit(b.dataset.example,'fixture')}));
window.addEventListener('pagehide',()=>{stopAudio();state.monitor?.();if(state.stream)state.stream.getTracks().forEach(t=>t.stop())});
(async()=>{
  controls();try{const h=await api('/api/health');state.serverVoice=h.voice_provider==='sarvam';
    g('auto-label').hidden=!state.serverVoice;
    g('mode').textContent=state.serverVoice?'Sarvam voice configured':'No-key mode';
    g('mic-help').textContent=state.serverVoice?'Recorded commands go to Sarvam for transcription. No raw audio is saved by this app.':
      recognitionClass?'Optional browser speech service; it may use the network. Examples and typed input work without keys.':'This browser has no speech recognition. Examples and typed input work without keys.';
    await loadCards();if(state.card)status('Saved card loaded.');
  }catch(e){status(e.message,true)}finally{state.busy=false;controls()}
})();
