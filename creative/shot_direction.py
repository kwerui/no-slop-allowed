from dataclasses import dataclass

@dataclass(frozen=True)
class ShotDirection:
    opening: str
    setting: str
    composition: str
    lighting: str
    materials: str
    palette: str
    atmosphere: str

    @classmethod
    def from_spec(cls, spec):
        return cls(spec['keyframe'], spec.get('setting') or spec.get('background', ''),
                   *(spec.get(key, '') for key in ('composition','lighting','materials','palette','atmosphere')))

    def visual_fields(self):
        return {key: value for key in ('setting','composition','lighting','materials','palette','atmosphere')
                if (value := getattr(self, key))}

def from_plan(plan, shot):
    concept = (getattr(plan, 'creative_planning', None) or {}).get('selected_concept') or {}
    spec = next((s for s in concept.get('shots', []) if s['shot_id'] == shot.shot_id), None)
    return ShotDirection.from_spec(spec) if spec else None
