import test from 'node:test';
import assert from 'node:assert/strict';
import {endpoint,playbackGate} from '../web/turn.mjs';

function build(){
  const gate=endpoint();let now=0;
  return (ms,rms)=>{let last;for(let i=0;i<ms;i+=32){last=gate.tick(rms,now);now+=32}return last};
}
test('background noise does not end the turn before speech',()=>{
  const tick=build();tick(384,.012);
  assert.equal(tick(3000,.012),'listening');
});
test('brief spikes and short pauses do not endpoint numbers',()=>{
  const tick=build();tick(384,.008);tick(96,.08);
  assert.equal(tick(1280,.008),'listening');
  assert.equal(tick(320,.08),'speech');
  assert.equal(tick(576,.008),'speech');
  assert.equal(tick(320,.08),'speech');
  assert.equal(tick(1120,.008),'end');
});
test('a new capture rejects delayed playback of an abandoned turn',()=>{
  const gate=playbackGate(), first=gate.current();
  assert.equal(gate.isCurrent(first),true);
  const second=gate.invalidate();
  assert.equal(gate.isCurrent(first),false);
  assert.equal(gate.isCurrent(second),true);
});
