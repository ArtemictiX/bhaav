type Clips = typeof import('../examples/practiceClips.json')
import visitLines from '../examples/visitLines.json'
import { useEffect, useId, useRef, useState } from 'react'
import { practiceCall, speakCallLine, transcribeAudioApi, type CallScript } from '../api'
import type { LangCode, Quote } from '../types'

type Props = {
  live: boolean
  liveAudio?: boolean
  onNote?: (text: string) => void
} & ({ quote: Quote; visitDemo?: boolean; onReceipt?: never } |
  { quote?: never; visitDemo: true; live: false; onReceipt: () => void; introLanguage?: 'hi-IN' | 'en-IN' })

function visitScript(hi: boolean): CallScript {
  return {
    kind: 'row', suggestion: null,
    turns: visitLines[hi ? 'hi-IN' : 'en-IN'],
    steps: hi ? ['नई रकम', 'दोहराई', 'पुष्टि'] : ['Offer', 'Read back', 'Confirmed'],
    recap: hi ? 'कृपया बिना विज़िट चार्ज के ₹1,700 का नया बिल भेजें।' :
      'Please send the revised ₹1,700 bill for the same work with the visit fee waived.',
  }
}

export function VoiceAgentPanel(props: Props) {
  const [open, setOpen] = useState(false)
  const [lang, setLang] = useState<LangCode>(props.onReceipt && props.introLanguage || 'en-IN')
  const [interactive, setInteractive] = useState(false)
  const [version, restart] = useState(0)
  const ref = useRef<HTMLDialogElement>(null)
  const desk = props.quote?.vendor_type === 'hospital' ? 'billing desk' : 'vendor'
  const titleId = useId()
  const intro = props.onReceipt && props.introLanguage
  useEffect(() => {
    if (!open) return
    const close = () => ref.current?.close()
    window.addEventListener('hashchange', close)
    return () => window.removeEventListener('hashchange', close)
  }, [open])
  return <>
    <button className={intro ? 'btn btn-primary' : 'btn'} aria-haspopup="dialog" onClick={() => {
      if (intro) setLang(intro)
      setInteractive(false)
      setOpen(true)
      ref.current?.showModal()
    }}>{props.visitDemo && !intro ? 'Play Sahaayak’s ₹300 example' : 'Play demo call'}</button>
    <dialog ref={ref} className="call-sheet" aria-labelledby={titleId} onClose={() => setOpen(false)}>
      <header><h2 id={titleId}>{props.visitDemo ? 'Sahaayak demo' : 'Call practice'}</h2>
        <button className="btn" onClick={() => ref.current?.close()}>Close</button>
      </header>
      {open && <>
        <p>Simulation only. No calls placed or savings logged.</p>
        <div className="call-actions">
          <select aria-label="Call language" value={lang} onChange={e => setLang(e.target.value as LangCode)}>
            <option value="en-IN">English</option><option value="hi-IN">हिन्दी</option>
          </select>
          {!props.visitDemo && <button className="btn" onClick={() => setInteractive(!interactive)}>
            {interactive ? 'Watch demo' : 'Play the ' + desk}
          </button>}
          <button className="text-action" onClick={() => restart(v => v + 1)}>{interactive ? 'Start over' : 'Replay'}</button>
        </div>
        <CallSession key={lang + interactive + version} {...props} lang={lang} interactive={interactive} desk={desk}/>
      </>}
    </dialog>
  </>
}

function CallSession({ liveAudio, quote, lang, interactive, live, desk, onNote, visitDemo, onReceipt }: Props & {
  lang: LangCode
  interactive: boolean
  desk: string
}) {
  const [script, setScript] = useState<CallScript | undefined>(() => visitDemo ? visitScript(lang === 'hi-IN') : undefined)
  const [visible, show] = useState(1)
  const [paused, pause] = useState(false)
  const [speed,setSpeed]=useState(1)
  const [captions, setCaptions] = useState(false)
  const [finished, finish] = useState(false)
  const [replies, setReplies] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copy, setCopy] = useState('')
  const [saved, setSaved] = useState(false)
  const [declined, setDeclined] = useState(false)
  const request = useRef<AbortController | null>(null)
  const recap = useRef<HTMLTextAreaElement>(null)
  const progress = useRef<HTMLOListElement>(null)
  const recording = useRef<HTMLAudioElement>(null)
  const [useLive, enableLive] = useState(false)
  const [readyLine, ready] = useState('')
  const [clips, setClips] = useState<Clips>([])
  const [blockedLine, blocked] = useState('')
  const audioCache = useRef(new Map<string,string>())
  const hi = lang === 'hi-IN'
  const count = interactive ? (script?.turns.length ?? 0) : visible
  const completed = !!script?.recap && (interactive || finished)
  const recapId = useId()

  useEffect(() => {
    if (!script) return
    const sheet = progress.current?.closest('dialog')
    if (count === 1 && sheet) sheet.scrollTop = 0
    else if (sheet) {
      const target = sheet.querySelector('.call-recap, form, [role=alert]') ?? progress.current
      target?.scrollIntoView({ block: 'nearest' })
    }
  }, [script, count, completed, declined, error])

  useEffect(() => {
    if (visitDemo || !quote) return
    const controller = new AbortController()
    request.current = controller
    Promise.all([practiceCall(quote, lang, interactive ? [] : null, controller.signal),
      import('../examples/practiceClips.json').then(m=>m.default).catch(()=>[])])
      .then(([data,files]) => { if (!controller.signal.aborted) {setClips(files);setScript(data)} })
      .catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => request.current?.abort()
  }, [quote, lang, interactive, visitDemo])

  const index=count-1
  // Older hosts return just the original transcript. Require a full prefix match
  // before using a recorded dialogue, including the package-specific closing.
  const legacy=script && !visitDemo && !script.voice_lines
    ? script.turns.map((turn,i)=>clips.find(c=>c.lang===lang && c.index===i && c.legacy===turn &&
      (i!==3 || c.package===(script.kind==='package')))?.line)
    : undefined
  const lines=script?.voice_lines ?? (legacy?.every((s):s is string=>!!s) ? legacy : script?.turns)
  const line=lines?.[index]
  const bundled=visitDemo ? lang+'-'+index+'.mp3' :
    clips.find(c=>c.index===index && c.lang===lang && c.line===line)?.file
  const canGenerate=!!liveAudio && !!quote && !bundled && !visitDemo && !!script?.voice_lines
  const waiting=canGenerate && !useLive && !captions
  const loadingVoice=canGenerate && useLive && !captions && readyLine!==line && !completed && !declined

  useEffect(()=>{
    if(!line || paused || finished || declined || waiting || (interactive && script?.recap))return
    const player=recording.current
    const controller=new AbortController()
    const {signal}=controller
    let timer:number
    function advance(){
      if(signal.aborted || interactive)return
      if(count===script?.turns.length)finish(true)
      else show(count+1)
    }
    function fallback(){
      if(signal.aborted)return
      clearTimeout(timer)
      blocked('')
      player?.pause()
      setCaptions(true)
      timer=window.setTimeout(advance,Math.max(1800,(line?.length ?? 0)*48))
    }
    function play(src:string){
      if(signal.aborted || !player)return
      if(player.getAttribute('src')!==src)player.src=src
      player.onended=()=>{
        if(signal.aborted)return
        clearTimeout(timer)
        timer=window.setTimeout(advance,300)
      }
      player.onerror=fallback
      player.onplaying=player.ontimeupdate=()=>{
        if(player.paused || player.ended || signal.aborted)return
        clearTimeout(timer)
        timer=window.setTimeout(fallback,30000)
      }
      timer=window.setTimeout(fallback,30000)
      if(player.ended)advance()
      else void player.play().catch(err=>{
        if(signal.aborted)return
        if(err?.name!=='NotAllowedError')return fallback()
        clearTimeout(timer)
        blocked(src)
      })
    }
    const cached=audioCache.current.get(line)
    if(!player || captions)fallback()
    else if(bundled)play('/examples/'+(visitDemo?'':'practice/')+bundled)
    else if(cached)play(cached)
    else if(quote && canGenerate && useLive){
      speakCallLine(quote,lang,interactive?replies:null,index,signal).then(data=>{
        if(signal.aborted)return
        if(data.line!==line || !data.audio_base64)throw new Error()
        const src='data:audio/mpeg;base64,'+data.audio_base64
        audioCache.current.set(line,src)
        ready(line)
        play(src)
      }).catch(fallback)
    }else fallback()
    return ()=>{
      controller.abort()
      clearTimeout(timer)
      if(player){player.onerror=player.onended=player.onplaying=player.ontimeupdate=null;player.pause()}
    }
  },[script,count,index,line,paused,finished,interactive,declined,visitDemo,captions,waiting,bundled,quote,canGenerate,useLive,lang,replies])

  function cycleSpeed(){
    const player=recording.current
    if(!player)return
    const next=speed===1 ? 0.8 : speed===0.8 ? 1.25 : 1
    // Preserve the speed across turns without restarting a clip or requesting speech.
    player.defaultPlaybackRate=next
    player.playbackRate=next
    setSpeed(next)
  }

  function resumeBlocked(){
    const player=recording.current
    if(!player || player.getAttribute('src')!==blockedLine)return
    const fail=()=>{if(player===recording.current && player.getAttribute('src')===blockedLine)setCaptions(true)}
    blocked('')
    void player.play().catch(fail)
  }

  async function submit() {
    if (busy || !draft.trim() || !quote) return
    const controller = new AbortController()
    request.current = controller
    const next = [...replies, draft.trim()]
    blocked('')
    setBusy(true)
    setError('')
    try {
      const data = await practiceCall(quote, lang, next, controller.signal)
      if (!controller.signal.aborted) {
        setReplies(next)
        setScript(data)
        setDraft('')
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Try that reply again.')
    } finally { if (!controller.signal.aborted) setBusy(false) }
  }

  async function copyRecap() {
    if (!recap.current) return
    try {
      await navigator.clipboard.writeText(recap.current.value)
      setCopy('Copied')
    } catch {
      recap.current?.select()
      setCopy('Select and copy the text manually.')
    }
  }

  return <>
    {!script && !error && <p role="status">Checking the ledger…</p>}
    {script && <>
      <div className="call-actions">
        {!interactive && !finished && !waiting && <>
          {!blockedLine && <button className="text-action" disabled={loadingVoice} onClick={() => pause(!paused)}>{paused ? 'Resume' : 'Pause'}</button>}
          <button className="text-action" onClick={() => { show(script.turns.length); finish(true) }}>Full transcript</button>
        </>}
        <audio hidden ref={recording} />
        {!waiting && !captions && !finished && !declined && !completed &&
          <button type="button" className="text-action" onClick={cycleSpeed}
            aria-label={`Playback speed ${speed}×. Change speed`}>Speed {speed}×</button>}
        {blockedLine && !finished && !declined && !completed &&
          <button type="button" className="btn" onClick={resumeBlocked}>Tap to play voice</button>}
        {waiting && !finished && !completed && !declined ? <>
          <small>Bulbul speaks the scripted lines and amounts. Each new line uses live credits.</small>
          <button type="button" className="btn" onClick={()=>enableLive(true)}>Play with Bulbul</button>
          <button type="button" className="text-action" onClick={()=>setCaptions(true)}>Text only</button>
        </> : <small>{captions ? 'Text playback' : bundled ? 'Recorded with Bulbul v4 Flash' :
          useLive ? (loadingVoice && !paused && !finished ? 'Preparing voice…' : 'Bulbul v4 Flash') : 'Text playback'}</small>}
      </div>
      <ol className="call-lines" aria-live="polite" lang={lang}>
        {(lines ?? script.turns).slice(0, count).map((spoken, i) => {
          const line=interactive && i%2 ? script.turns[i] : spoken
          return <li key={i} aria-current={i === count - 1 && !finished ? 'step' : undefined}>
          <strong>{i % 2 ? (interactive ? 'You' : desk === 'vendor' ? 'Vendor' : 'Billing desk') : visitDemo ? 'Sahaayak' : 'BHAAV'}</strong>
          <span>{line.split(/(₹[0-9,]+(?:\.\d+)?)/g).map((part,j) =>
            part.startsWith('₹') ? <mark key={j}>{part}</mark> : part)}</span>
        </li>})}
      </ol>
      <ol ref={progress} className="call-checks" lang={lang} aria-label="Practice checks">
        {script.steps.map((step, i) => {
          const checked = i + 1 < count && (interactive || finished || i + 2 < count)
          return <li key={step} className={checked ? 'checked' : ''}>{checked ? '✓ ' : '○ '}{step}</li>
        })}
      </ol>
      {declined && <p role="status">Unresolved. Ask for the calculation or package terms in writing before paying.</p>}
      {interactive && !declined && script.suggestion && <form onSubmit={e => { e.preventDefault(); void submit() }}>
        <label htmlFor="vendor-reply">{replies.length ? 'Confirm the readback' : script.kind === 'package' ? 'Offer a written list' : 'State the revised amount'}</label>
        <div className="call-actions">
          <input id="vendor-reply" value={draft} maxLength={96} disabled={busy} autoComplete="off"
            onChange={e => { setDraft(e.target.value); setError('') }}/>
          <button className="btn btn-primary" disabled={busy || !draft.trim()}>Check reply</button>
        </div>
        <button type="button" className="text-action" disabled={busy} onClick={() => {
          setDraft(script.suggestion ?? ''); setError('')
        }}>Use “{script.suggestion}”</button>
        <button type="button" className="text-action" disabled={busy} onClick={() => {
          setError(''); setDeclined(true)
        }}>Decline</button>
        {live && <VoiceInput disabled={busy || loadingVoice} onText={setDraft} onError={setError} onBusy={value=>{if(value)recording.current?.pause();setBusy(value)}}/>}
      </form>}
      {completed && <div className="call-recap">
        <label htmlFor={recapId}>WhatsApp follow-up</label>
        <textarea ref={recap} id={recapId} readOnly lang={lang} rows={3} value={script.recap ?? ''}/>
        <div className="call-actions">
          <button className="btn btn-primary" onClick={copyRecap}>Copy draft</button>
          {visitDemo && <button className="btn" onClick={e => {
            e.currentTarget.closest('dialog')?.close()
            if (onReceipt) return onReceipt()
            const panel = document.querySelector<HTMLDetailsElement>('#corrected-receipt')
            if (panel) {
              panel.open = true
              panel.querySelector('summary')?.focus()
              panel.scrollIntoView({ block: 'start' })
            }
          }}>Check the sample receipt</button>}
          {onNote && <button className="text-action" disabled={saved} onClick={() => {
            onNote((script.kind === 'package' ? 'Package exclusions' : script.kind === 'row' ? 'Line amount' : 'Subtotal') +
              (hi ? ' in Hindi' : ' in English') + (interactive ? ' (role play)' : ' (demo)'))
            setSaved(true)
          }}>{saved ? 'Added to Outcomes for this session' : 'Add practice note to Outcomes'}</button>}
        </div>
        {copy && <small role="status">{copy}</small>}
      </div>}
    </>}
    {error && <p role="alert">{error}</p>}
  </>
}

function VoiceInput({ disabled, onText, onError, onBusy }: {
  disabled: boolean
  onText: (s: string) => void
  onError: (s: string) => void
  onBusy: (b: boolean) => void
}) {
  const [recording, setRecording] = useState(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const active = useRef<AbortController | null>(null)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => {
    active.current?.abort()
    clearTimeout(timer.current)
    recorder.current?.stream.getTracks().forEach(track => track.stop())
  }, [])
  async function toggle() {
    if (recording) { recorder.current?.stop(); return }
    const controller = new AbortController()
    active.current = controller
    onBusy(true)
    onError('')
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (controller.signal.aborted) { stream.getTracks().forEach(track => track.stop()); return }
      const rec = new MediaRecorder(stream)
      recorder.current = rec
      const chunks: Blob[] = []
      rec.ondataavailable = e => chunks.push(e.data)
      rec.onstop = async () => {
        clearTimeout(timer.current)
        rec.stream.getTracks().forEach(track => track.stop())
        if (controller.signal.aborted) return
        setRecording(false)
        try {
          const result = await transcribeAudioApi(new Blob(chunks, { type: rec.mimeType }), controller.signal)
          if (!controller.signal.aborted) {
            if (!result.transcript.trim() || result.transcript.length > 96) onError('Type a short reply instead.')
            else onText(result.transcript.trim())
          }
        } catch {
          if (!controller.signal.aborted) onError('Transcription unavailable. Type your reply.')
        } finally { if (!controller.signal.aborted) onBusy(false) }
      }
      rec.start()
      setRecording(true)
      timer.current = window.setTimeout(() => { if (rec.state === 'recording') rec.stop() }, 28000)
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      if (!controller.signal.aborted) { onError('Microphone unavailable. Type your reply.'); onBusy(false) }
    }
  }
  return <div><button type="button" className="btn" disabled={disabled && !recording} onClick={toggle}>
    {recording ? 'Stop and transcribe' : 'Record with Saaras'}
  </button><small> Up to 28 seconds. Review the transcript before submitting.</small></div>
}
