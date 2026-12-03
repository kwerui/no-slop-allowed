import {test} from 'node:test';
import assert from 'node:assert/strict';
import {pointerGesture} from '../src/pointer-gesture.js';
function fixture(){const target=new EventTarget(),capture=new EventTarget();let held=false;capture.setPointerCapture=()=>held=true;capture.hasPointerCapture=()=>held;capture.releasePointerCapture=()=>held=false;const calls=[];
 pointerGesture({pointerId:7},{capture,target,move:()=>calls.push('move'),commit:()=>calls.push('commit'),cancel:()=>calls.push('cancel')});
 return {target,capture,calls,held:()=>held,emit(name,id=7){const event=new Event(name);event.pointerId=id;target.dispatchEvent(event);}};}
test('pointer cancellation rolls back once, releases capture and removes all mutation listeners',()=>{const f=fixture();f.emit('pointermove',9);f.emit('pointermove');f.emit('pointercancel');f.emit('pointermove');f.emit('pointerup');assert.deepEqual(f.calls,['move','cancel']);assert.equal(f.held(),false);});
test('pointer completion commits once and blur or lost capture rolls back',()=>{const f=fixture();f.emit('pointerup');f.emit('blur');assert.deepEqual(f.calls,['commit']);for(const name of ['blur','lostpointercapture']){const g=fixture();(name==='blur'?g.target:g.capture).dispatchEvent(new Event(name));g.emit('pointerup');assert.deepEqual(g.calls,['cancel']);}});
