import { speakGuidance, transcribeAudioApi } from '../api'
import { voiceWav } from './voiceWav'

export async function recordQuestion(signal:AbortSignal, ready:(stop:()=>void)=>void, sending:()=>void) {
  const stream = await navigator.mediaDevices.getUserMedia({audio:true})
  const release = ()=>stream.getTracks().forEach(t=>t.stop())
  let blob:Blob
  try {
    signal.throwIfAborted()
    const recorder = new MediaRecorder(stream)
    const chunks:Blob[]=[]
    blob=await new Promise<Blob>((resolve,reject)=>{
      const stop=()=>{if(recorder.state==='recording')recorder.stop()}
      const cancel=()=>{stop();reject(new Error('Cancelled'))}
      const timer=setTimeout(stop,25000)
      signal.addEventListener('abort',cancel,{once:true})
      recorder.ondataavailable=e=>chunks.push(e.data)
      recorder.onerror=()=>reject(new Error('Recording failed'))
      recorder.onstop=()=>resolve(new Blob(chunks,{type:recorder.mimeType||'audio/webm'}))
      try { recorder.start(); ready(stop) }
      catch(err){ reject(err) }
      function clear(){clearTimeout(timer);signal.removeEventListener('abort',cancel)}
      recorder.addEventListener('stop',clear,{once:true})
      recorder.addEventListener('error',clear,{once:true})
    })
  } finally {release()}
  signal.throwIfAborted()
  if(!blob.size)throw new Error('No recording')
  sending()
  const bytes=await voiceWav(blob,0.15,28)
  signal.throwIfAborted()
  const result=await transcribeAudioApi(new Blob([bytes],{type:'audio/wav'}),signal)
  if(result.source!=='live'||!result.transcript?.trim())throw new Error('Empty transcript')
  return result.transcript.trim()
}

export async function playAnswer(signal:AbortSignal,lang:string,phrase:number,gap:string|null,answer:string,live:boolean){
  let failure:unknown
  if(live){
    try {
      const {audio_base64}=await speakGuidance(lang,phrase,gap,signal)
      signal.throwIfAborted()
      if(audio_base64){
        const audio=new Audio('data:audio/mpeg;base64,'+audio_base64)
        await new Promise<void>((resolve,reject)=>{
          const cancel=()=>{audio.pause();audio.removeAttribute('src');resolve()}
          signal.addEventListener('abort',cancel,{once:true})
          audio.onended=()=>resolve()
          audio.onerror=()=>reject(new Error('Audio unavailable'))
          audio.play().catch(reject)
        })
        return
      }
    }catch(err){signal.throwIfAborted();failure=err}
  }
  const code=lang==='hinglish'?'en-IN':lang
  const voice=window.speechSynthesis?.getVoices().find(v=>v.localService && v.lang.replace('_','-').toLowerCase().startsWith(code.slice(0,2)))
  if(!voice)throw failure ?? new Error('No installed voice')
  await new Promise<void>((resolve,reject)=>{
    const u=new SpeechSynthesisUtterance(answer)
    u.voice=voice;u.lang=voice.lang
    u.onend=()=>resolve()
    u.onerror=()=>reject(failure ?? new Error('Device voice failed'))
    signal.addEventListener('abort',()=>{window.speechSynthesis.cancel();resolve()},{once:true})
    window.speechSynthesis.speak(u)
  })
}
