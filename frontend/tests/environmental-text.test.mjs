import assert from 'node:assert/strict';
import {test} from 'node:test';
import {projectFromTimeline} from '../src/editor-import.js';

test('a source surface remains separately editable when the canonical timeline is imported', () => {
  const digest='a'.repeat(64);
  const source={id:'asset',name:'Wooden sign',kind:'video',duration:2,width:400,height:240,sha256:digest};
  const spec={text:'HÔTEL 27',source_sha256:digest,reference_frame:0};
  const timeline={canvas:{width:400,height:240},fps:'12/1',video_track:[
    {kind:'video',asset:{asset_id:'asset',sha256:digest},fit:'contain',timeline_in:0,duration_ticks:12,
      source_in_ticks:4,environmental_text:spec}
  ]};
  const {layers}=projectFromTimeline(timeline,{asset:source});
  assert.equal(layers[0].in,4);
  assert.equal(layers[0].environmental_text.text,'HÔTEL 27');
  layers[0].environmental_text.text='NORTH PIER';
  assert.equal(spec.text,'HÔTEL 27');
  assert.equal(layers[0].assetId,'asset');
});
