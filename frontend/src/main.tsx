import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

type Lang = 'en-IN' | 'te-IN'
type Card = {
  vehicle: string; revision: number; items: Record<string, number>; payments: number[];
  finalized: boolean; pending: {token: string; prompt: string} | null; can_undo: boolean;
  total_paise: number; paid_paise: number; due_paise: number;
}
type Result = {status: string; message: string; card: Card | null; replayed: boolean}
type RequestBody = {command_id: string; expected_revision: number; transcript: string; language: Lang; confirmation_token: string | null}
type SavedCard = {id: string; card: Card}
type EventRow = {revision: number; kind: string; command_id: string}
const format = (paise: number) => new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', minimumFractionDigits: 0, maximumFractionDigits: 2}).format(paise / 100)
const uuid = () => crypto.randomUUID()
const examples = {
  en: ['New job for Activa', 'Add engine oil for 650', 'Add labour for 200', 'Set labour to 250', 'Add front brake pads for 450', 'Add rear brake pads for 400', 'Remove brake pads', 'Remove rear brake pads', 'Record payment of 500'],
  te: ['కొత్త జాబ్ కార్డ్ Activa', 'ఇంజిన్ ఆయిల్ ౬౫౦ జోడించు', 'లేబర్ 200 పెట్టు', 'లేబర్ రెండు వందల యాభై చేయి', 'ముందు బ్రేక్ ప్యాడ్లు 450 జోడించు', 'వెనుక బ్రేక్ ప్యాడ్లు 400 జోడించు', 'బ్రేక్ ప్యాడ్లు తీసేయి', 'వెనుక బ్రేక్ ప్యాడ్లు తీసేయి', 'పేమెంట్ ఐదు వందలు'],
}
const labels: Record<string, string> = {'engine oil':'ఇంజిన్ ఆయిల్', labour:'లేబర్', 'front brake pads':'ముందు బ్రేక్ ప్యాడ్లు', 'rear brake pads':'వెనుక బ్రేక్ ప్యాడ్లు', 'spark plug':'స్పార్క్ ప్లగ్', 'air filter':'ఎయిర్ ఫిల్టర్', 'chain lube':'చైన్ లూబ్'}

class HttpError extends Error {
  constructor(public status: number, message: string) { super(message) }
}
async function request(path: string, init?: RequestInit) {
  const response = await fetch('/api' + path, init)
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new HttpError(response.status, typeof data?.detail === 'string' ? data.detail : 'Request failed. Please try again.')
  }
  return response
}
const json = (body: unknown) => ({method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
const describe = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong.'

function App() {
  const [id, setId] = useState(() => {
    const saved = localStorage.getItem('kaarigar-card')
    return saved && /^[a-f0-9-]{36}$/i.test(saved) ? saved : uuid()
  })
  const [language, setLanguage] = useState<Lang>('en-IN')
  const [voice, setVoice] = useState<'checking'|'sarvam'|'keyless'|'offline'>('checking')
  const [card, setCard] = useState<Card | null>(null)
  const [saved, setSaved] = useState<SavedCard[]>([])
  const [events, setEvents] = useState<EventRow[]>([])
  const [text, setText] = useState('')
  const [source, setSource] = useState('Typed')
  const [message, setMessage] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [recording, setRecording] = useState(false)
  const [muted, setMuted] = useState(false)
  const [retry, setRetry] = useState<RequestBody | null>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const captureTimer = useRef<number | undefined>(undefined)
  const audio = useRef<HTMLAudioElement | null>(null)
  const audioUrl = useRef<string | null>(null)
  const speechEpoch = useRef(0)
  const inFlight = useRef(false)
  const te = language === 'te-IN'
  const t = (en: string, telugu: string) => te ? telugu : en

  async function refreshList() {
    setSaved(await (await request('/cards')).json())
  }
  async function refreshEvents(cardId: string) {
    setEvents(await (await request('/cards/' + cardId + '/events')).json())
  }
  useEffect(() => {
    let current = true
    localStorage.setItem('kaarigar-card', id)
    setLoading(true)
    Promise.all([
      request('/cards/' + id).then(r => r.json()),
      request('/cards/' + id + '/events').then(r => r.json()),
      request('/cards').then(r => r.json()),
      request('/health').then(r => r.json()),
    ]).then(([data, history, cards, health]) => {
      if (!current) return
      setCard(data); setEvents(history); setSaved(cards); setVoice(health.voice)
    }).catch(e => {
      if (current) { setVoice('offline'); setNotice(describe(e)) }
    }).finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [id])

  function stopSpeech() {
    speechEpoch.current++
    audio.current?.pause()
    if (audioUrl.current) URL.revokeObjectURL(audioUrl.current)
    audioUrl.current = null
    window.speechSynthesis?.cancel()
  }
  function deviceSpeech(value: string, lang: Lang) {
    if (!('speechSynthesis' in window)) return
    const engine = window.speechSynthesis
    const match = engine.getVoices().find(v => v.localService && v.lang.toLowerCase().startsWith(lang.slice(0,2)))
    if (!match) return
    const utterance = new SpeechSynthesisUtterance(value)
    utterance.voice = match; utterance.lang = lang
    engine.speak(utterance)
  }
  async function speak(value: string, lang: Lang) {
    stopSpeech()
    const epoch = speechEpoch.current
    if (voice !== 'sarvam') { deviceSpeech(value, lang); return }
    try {
      const blob = await (await request('/speech/speak', json({message:value, language:lang}))).blob()
      if (epoch !== speechEpoch.current) return
      audioUrl.current = URL.createObjectURL(blob)
      audio.current = new Audio(audioUrl.current)
      await audio.current.play()
    } catch {
      if (epoch === speechEpoch.current) deviceSpeech(value, lang)
    }
  }

  async function submit(value = text, prior: RequestBody | null = null) {
    if (!value.trim() || inFlight.current || loading || recording || (retry && !prior)) return
    const body = prior ?? {command_id: uuid(), expected_revision: card?.revision ?? 0, transcript: value,
      language, confirmation_token: card?.pending?.token ?? null}
    inFlight.current = true
    setBusy(true); setNotice('')
    try {
      const reply: Result = await (await request('/cards/' + id + '/commands', json(body))).json()
      setRetry(null); setCard(reply.card); setMessage(reply.message); setText('')
      if (!muted) void speak(reply.message, body.language)
      void Promise.all([refreshEvents(id), refreshList()]).catch(e => setNotice(describe(e)))
      if (reply.replayed) {
        const current = await (await request('/cards/' + id)).json()
        setCard(current)
      }
    } catch (e) {
      setNotice(describe(e))
      if (e instanceof HttpError && e.status === 409) {
        setRetry(null)
        try {
          setCard(await (await request('/cards/' + id)).json())
          await refreshEvents(id)
        } catch { setNotice('Card changed and could not be refreshed. Reload before continuing.') }
      } else if (!(e instanceof HttpError) || e.status >= 500) {
        setRetry(body)
      }
    } finally { setBusy(false); inFlight.current = false }
  }

  async function startRecording() {
    if (voice !== 'sarvam' || inFlight.current || recording || retry) return
    setNotice('')
    stopSpeech()
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setNotice('Microphone capture needs HTTPS or localhost and a supported browser.'); return
    }
    let stream: MediaStream | undefined
    inFlight.current = true; setBusy(true)
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:true})
      const mime = ['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(m => MediaRecorder.isTypeSupported(m))
      const rec = new MediaRecorder(stream, mime ? {mimeType:mime} : undefined)
      const chunks: Blob[] = []
      const tracks = stream.getTracks()
      recorder.current = rec
      rec.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      rec.onstop = async () => {
        tracks.forEach(track => track.stop())
        window.clearTimeout(captureTimer.current)
        recorder.current = null
        setRecording(false); setBusy(true)
        try {
          const type = rec.mimeType || chunks[0]?.type || 'audio/webm'
          const ext = type.includes('mp4') ? 'mp4' : type.includes('ogg') ? 'ogg' : type.includes('wav') ? 'wav' : 'webm'
          const form = new FormData()
          form.append('file', new Blob(chunks, {type}), 'command.' + ext)
          form.append('language', language)
          const response = await (await request('/speech/transcribe', {method:'POST',body:form})).json()
          setText(response.transcript); setSource('Sarvam transcript')
        } catch (e) { setNotice(describe(e)) }
        finally { inFlight.current = false; setBusy(false) }
      }
      rec.start()
      captureTimer.current = window.setTimeout(() => { if (rec.state === 'recording') rec.stop() }, 18_000)
      setRecording(true); setBusy(false)
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      recorder.current = null; inFlight.current = false; setBusy(false)
      setNotice('Microphone unavailable. Check permissions or use a transcript.')
    }
  }

  function chooseCard(next: string) {
    stopSpeech(); setId(next); setCard(null); setEvents([]); setText(''); setSource('Typed'); setMessage(''); setNotice('')
  }

  async function copySummary() {
    if (!card?.finalized) return
    const lines = Object.entries(card.items).map(([k,v]) => k + '  ' + format(v))
    const out = ['KaarigarVani · ' + card.vehicle, ...lines, 'Total ' + format(card.total_paise),
      'Paid ' + format(card.paid_paise), 'Due ' + format(card.due_paise)].join('\n')
    try { await navigator.clipboard.writeText(out); setNotice('Job summary copied.') }
    catch { setNotice('Clipboard unavailable in this browser.') }
  }

  const disabled = busy || recording || loading || Boolean(retry)
  const hints = te ? examples.te : examples.en
  const choices = !card ? hints.slice(0,1) : hints.slice(1)
  return <>
    <header className="top"><div className="brand"><span className="mark" aria-hidden="true">KV</span><div>KaarigarVani<small>{t('WORKSHOP DESK','వర్క్‌షాప్ డెస్క్')}</small></div></div>
      <label className="lang"><span className="sr">Readback language</span><select aria-label="Readback language" value={language} disabled={disabled} onChange={e => setLanguage(e.target.value as Lang)}><option value="en-IN">English</option><option value="te-IN">తెలుగు</option></select></label>
    </header>
    <main>
      <div className="intro"><div><p className="eyebrow">{t('TWO-WHEELER SERVICE','టూ వీలర్ సర్వీస్')}</p><h1>{t('Workshop job card','వర్క్‌షాప్ జాబ్ కార్డ్')}</h1></div>
        <button className="outline" disabled={disabled} onClick={() => chooseCard(uuid())}>{t('+ New card','+ కొత్త కార్డ్')}</button></div>
      {saved.length > 0 && <label className="previous">{t('Recent cards','ఇటీవలి కార్డులు')}<select aria-label="Recent cards" disabled={disabled} value={saved.some(s => s.id === id) ? id : ''} onChange={e => e.target.value && chooseCard(e.target.value)}>
        <option value="" disabled>{t('Open a card…','కార్డ్ తెరవండి…')}</option>
        {saved.map(s => <option key={s.id} value={s.id}>{s.card.vehicle} · {s.card.finalized ? 'Finalized' : 'Draft'} · {s.id.slice(0,6)}</option>)}</select></label>}
      <div className="layout">
        <section className="panel input">
          <div className="panelHead"><h2>{t('Voice command','వాయిస్ కమాండ్')}</h2><span className={voice === 'sarvam' ? 'tag live' : 'tag'}>{voice === 'sarvam' ? 'Sarvam configured' : voice === 'keyless' ? 'Keyless mode' : voice === 'offline' ? 'API offline' : 'Connecting'}</span></div>
          <button className={'mic ' + (recording ? 'recording' : '')} disabled={voice !== 'sarvam' || (disabled && !recording)}
            onClick={() => recording ? recorder.current?.stop() : void startRecording()}>
            <span className="micIcon" aria-hidden="true">{recording ? '■' : <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-3 0h6"/></svg>}</span>
            <span>{recording ? t('Stop recording','రికార్డింగ్ ఆపండి') : t('Push to talk','మాట్లాడటానికి నొక్కండి')}<small>{voice === 'keyless' ? t('Use a sample or type below','నమూనా వాడండి లేదా టైప్ చేయండి') : t('Tap to start, tap to stop','ప్రారంభించడానికి, ఆపడానికి నొక్కండి')}</small></span>
          </button>
          <form onSubmit={e => {e.preventDefault(); void submit()}}>
            <label htmlFor="transcript">{t('Command transcript','కమాండ్ టెక్స్ట్')} <small>{source}</small></label>
            <textarea id="transcript" maxLength={240} value={text} disabled={disabled}
              placeholder={hints[card ? 1 : 0]} onChange={e => {setText(e.target.value); setSource(source === 'Sarvam transcript' || source === 'Edited Sarvam transcript' ? 'Edited Sarvam transcript' : 'Typed')}}/>
            <button className="primary" disabled={disabled || !text.trim()}>{busy ? t('Working…','చేస్తున్నాను…') : t('Run command','కమాండ్ అమలు చేయండి')}</button>
          </form>
          <details className="samples" open={!card || undefined}><summary>{t('Sample commands','నమూనా కమాండ్లు')}</summary>
            <div className="chips">{choices.map(sample => <button key={sample} className="chip" disabled={disabled} onClick={() => {setText(sample);setSource('Sample transcript')}}>{sample}</button>)}</div>
          </details>
          <div className="readback" aria-live="polite"><strong>{t('Readback','స్పందన')}</strong>
            <p>{message || t('The result of your command will appear here.','మీ కమాండ్ ఫలితం ఇక్కడ కనిపిస్తుంది.')}</p>
            <div className="mini"><label><input type="checkbox" checked={muted} onChange={e => {setMuted(e.target.checked); if (e.target.checked) stopSpeech()}}/> {t('Mute','మ్యూట్')}</label>
            {message && <button className="link" onClick={() => void speak(message, language)}>{t('Play readback','వినండి')}</button>}</div></div>
          {notice && <p className="notice" role="alert">{notice}</p>}
          {retry && <button className="outline" disabled={busy} onClick={() => void submit(retry.transcript, retry)}>Retry same command</button>}
        </section>
        <section className="panel job"><div className="panelHead"><div><p className="eyebrow">{t('SERVICE RECORD','సర్వీస్ రికార్డ్')}</p><h2>{card?.vehicle || t('No job open','జాబ్ ఇంకా తెరవలేదు')}</h2></div>
          {card && <span className={'tag ' + (card.finalized ? 'live' : '')}>{card.finalized ? t('Finalized','పూర్తయింది') : t('Draft','డ్రాఫ్ట్')}</span>}</div>
          {card?.pending && <div className="pending"><strong>{t('Confirmation needed','నిర్ధారణ అవసరం')}</strong><p>{card.pending.prompt}</p>
            <div className="actions"><button className="primary" disabled={disabled} onClick={() => void submit('confirm')}>{t('Confirm','అవును')}</button><button className="outline" disabled={disabled} onClick={() => void submit('cancel')}>{t('Cancel','వద్దు')}</button></div></div>}
          {card && Object.keys(card.items).length ? <ul className="items">{Object.entries(card.items).map(([item, value]) => <li key={item}><span>{te ? labels[item] : item}</span><b>{format(value)}</b></li>)}</ul> :
            <p className="empty">{t('Charges appear here when you add them.','జోడించిన ఛార్జీలు ఇక్కడ కనిపిస్తాయి.')}</p>}
          <dl className="totals"><div><dt>{t('Total','మొత్తం')}</dt><dd>{format(card?.total_paise ?? 0)}</dd></div>
            <div><dt>{t('Paid','చెల్లింపు')}</dt><dd>{format(card?.paid_paise ?? 0)}</dd></div>
            <div className="due"><dt>{t('Due','బాకీ')}</dt><dd>{format(card?.due_paise ?? 0)}</dd></div></dl>
          {card && <div className="actions"><button className="outline" disabled={disabled} onClick={() => void submit('review')}>{t('Review','రివ్యూ')}</button>
            {!card.finalized && <><button className="outline" disabled={disabled || !card.can_undo || !!card.pending} onClick={() => void submit('undo')}>{t('Undo','అన్డు')}</button>
              <button className="primary" disabled={disabled || !!card.pending || !Object.keys(card.items).length} onClick={() => void submit('save job card')}>{t('Finalize','సేవ్')}</button></>}
            {card.finalized && <button className="primary" onClick={() => void copySummary()}>{t('Copy summary','సారాంశం కాపీ')}</button>}</div>}
          {card && <details className="history"><summary>{t('Change history','మార్పుల చరిత్ర')} · r{card.revision}</summary><ol>{events.map(e => <li key={e.command_id}><span>r{e.revision}</span> {e.kind}</li>)}</ol></details>}
        </section>
      </div>
    </main>
  </>
}
createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)

