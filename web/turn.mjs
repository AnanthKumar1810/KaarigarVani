// Transport-independent turn handling: hysteresis, debounce and stale-audio guard.
export function endpoint({warmMs=320,minVoiceMs=192,quietMs=1056,initialFloor=.009}={}){
  let floor=initialFloor, start=null, last=null, hot=0, cold=0, speech=false;
  return {
    tick(rms,now){
      if(!Number.isFinite(rms)||!Number.isFinite(now)||rms<0)return 'listening';
      if(start===null){start=last=now;return 'warming'}
      if(now<=last)return 'listening';
      const dt=Math.min(64,now-last);last=now;
      if(now-start<warmMs){
        floor=Math.min(.028,Math.max(.003,floor*.86+rms*.14));
        return 'warming';
      }
      const high=Math.max(.015,floor*2.7), low=Math.max(.010,floor*1.65);
      if(!speech){
        if(rms>=high)hot+=dt;
        else {hot=0;if(rms<=low)floor=Math.max(.003,Math.min(.028,.94*floor+.06*rms));}
        if(hot>=minVoiceMs){speech=true;return 'speech'}
        return 'listening';
      }
      if(rms<=low)cold+=dt;else cold=0;
      return cold>=quietMs?'end':'speech';
    }
  };
}
export function playbackGate(){
  let seq=0;
  return {invalidate:()=>++seq,current:()=>seq,isCurrent:n=>n===seq};
}
