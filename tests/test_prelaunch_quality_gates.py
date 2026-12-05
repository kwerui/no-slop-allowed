"""Quality-gate regressions BUG-15..21: negative cases that must never become passing evidence.
Local fakes only; no provider requests."""
import pytest

from core.providers import ProviderResult

BAD_OCR = [None, 'text', {}, {'results': None}, {'results': ['a']}, {'results': 'SALE', 'error': 'boom'},
           {'results': 'SALE', 'partial': True}, {'error': {'message': 'quota'}}]


# ── BUG-15 ───────────────────────────────────────────────────────────────────────────────────────
class FakeSync:
    def __init__(self, output, status='succeeded'): self.output, self.status = output, status
    paid = False
    def upload(self, path, **kw): return ProviderResult('succeeded', output={'url': 'https://cdn/f.png'})
    def call(self, endpoint, args, **kw): return ProviderResult(self.status, output=self.output)


@pytest.mark.parametrize('output', BAD_OCR)
def test_asset_and_final_cut_ocr_reject_malformed_envelopes(output, monkeypatch):
    from core.analyzers import GatewayVLM
    monkeypatch.setattr('core.analyzers.require_transfer_preflight', lambda *a, **k: None)
    with pytest.raises(ValueError, match='OCR response'):
        GatewayVLM(FakeSync(output)).ocr('f.png')


@pytest.mark.parametrize('output', BAD_OCR)
def test_textcheck_ocr_rejects_malformed_envelopes(output, monkeypatch):
    import textcheck
    class C:
        def upload_file(self, p): return 'u'
        def subscribe(self, *a, **k): return output
    monkeypatch.setattr('core.providers.require_gateway_fal_client', lambda **kw: C())
    with pytest.raises(ValueError, match='OCR response'):
        textcheck._fal_ocr('f.png')


def test_complete_ocr_envelopes_still_read(monkeypatch):
    from core.analyzers import GatewayVLM
    monkeypatch.setattr('core.analyzers.require_transfer_preflight', lambda *a, **k: None)
    assert [r.text for r in GatewayVLM(FakeSync({'results': ' SALE\n50% '})).ocr('f.png')] == ['SALE 50%']
    assert GatewayVLM(FakeSync({'results': ''})).ocr('f.png') == []          # a genuine read of no text


# ── BUG-16 ───────────────────────────────────────────────────────────────────────────────────────
from core.requirements import stray_text, unexpected_text_checks          # noqa: E402
from core.evaluation import TextRead                                         # noqa: E402
from core.schemas import OverlaySpec, Plan, Shot                           # noqa: E402


def two_shot_plan(**s1):
    shots = [Shot(**{'shot_id': 's1', 'duration_s': 2, 'description': 'bag', 'modality': 'generated_video',
                     'motion_requirement': 'camera', **s1}),
             Shot(shot_id='s2', duration_s=2, description='trunk', modality='generated_video',
                  motion_requirement='camera', permitted_text=['Maison 1854', 'Paris atelier'])]
    return Plan(plan_id='p', brief_id='b', concept='c', format='ad', duration_s=4, shots=shots,
                must_keep=['Monogram canvas'])


def unexpected(plan, text, t=1.0):
    return {c.check_id: c for c in unexpected_text_checks(plan, [TextRead(text=text, time_s=t)], None)}['text:unexpected@s1']


@pytest.mark.parametrize('text', ['$499', 'SALE 50%', '2024', 'Monogram 1854', 'MAISON PARIS', 'Paris 1854'])
def test_unauthorized_numbers_and_foreign_or_recombined_text_fail(text):
    """Numbers are no longer discarded, and another shot's permitted text or a must_keep item is no blanket
    permission inside this shot's generated picture."""
    c = unexpected(two_shot_plan(permitted_text=['Monogram']), text)
    assert c.state == 'FAIL', text


def test_recombined_fragments_of_permitted_phrases_fail():
    phrases = ['Maison 1854', 'Paris atelier']
    assert stray_text('MAISON 1854 PARIS ATELIER', phrases) == []          # two whole phrases
    assert stray_text('PARIS', phrases) == []                              # one fragment of one phrase
    assert stray_text('MAISON ATELIER', phrases) == ['maison atelier']     # recombined
    assert stray_text('MAISON 1855', phrases) == ['maison 1855']           # a different year
    assert stray_text('1854', phrases) == ['1854']                         # a number outside its phrase


def test_shot_specific_permitted_text_still_passes():
    plan = two_shot_plan(permitted_text=['Summer 2025 collection'],
                         overlays=[OverlaySpec(overlay_id='o1', text='Now €299', start_s=0.5, end_s=1.5)])
    assert unexpected(plan, 'SUMMER 2025 COLLECTION').state == 'PASS'
    assert unexpected(plan, 'NOW €299').state == 'PASS'                   # inside the overlay interval
    assert unexpected(plan, 'NOW €299', t=1.9).state == 'FAIL'            # outside it


def test_keyframe_text_check_uses_the_same_shot_permissions(tmp_path):
    from core.analyzers import Analyzers
    from core.evaluation import _keyframe_text_check
    plan = two_shot_plan(permitted_text=['Monogram'])
    run = lambda text: _keyframe_text_check(tmp_path / 'k.png', plan, plan.shots[0], Analyzers(
        ocr=lambda p, deadline=None: [TextRead(text=text)]), None)[0].state   # OCR stage; BUG-01 corroborates
    assert run('MONOGRAM') == 'PASS'
    assert run('MONOGRAM $499') == 'FAIL' and run('Maison 1854') == 'FAIL'


# ── BUG-17 ───────────────────────────────────────────────────────────────────────────────────────
def _entry(tmp_path, evaluated: bytes, on_disk: bytes, accepted_hash=True):
    import hashlib
    from core.pipeline import Entry
    from core.schemas import Candidate, EvaluationReport
    src = tmp_path / 'cand.mp4'; src.write_bytes(on_disk)
    sha = hashlib.sha256(evaluated).hexdigest()
    cand = Candidate.model_construct(candidate_id='c1', asset_uri=str(src), sha256=sha, round=1)
    ev = EvaluationReport.model_construct(subject_sha256=sha if accepted_hash else None, verdict='PASS',
                                          blocking=[], checks=[])
    return Entry(candidate=cand, evaluation=ev)


@pytest.mark.parametrize('accepted', [True, False])
def test_final_export_whose_bytes_differ_from_the_evaluated_cut_is_not_published(tmp_path, accepted):
    from core.pipeline import PackageNotAdmitted, _package
    from core.trace import Tracer
    e = _entry(tmp_path, b'evaluated cut', b'swapped bytes')
    (tmp_path / 'final.mp4').write_bytes(b'previous')
    with pytest.raises(PackageNotAdmitted, match='differ'):
        _package(tmp_path, Tracer('b.md', run_id='run_x'), [e], e if accepted else None)
    assert (tmp_path / 'final.mp4').read_bytes() == b'previous' and not (tmp_path / 'final.mp4.part').exists()


def test_accepted_cut_without_an_evaluated_hash_is_not_published(tmp_path):
    from core.pipeline import PackageNotAdmitted, _package
    from core.trace import Tracer
    e = _entry(tmp_path, b'cut', b'cut', accepted_hash=False)
    with pytest.raises(PackageNotAdmitted, match='no evaluated subject hash'):
        _package(tmp_path, Tracer('b.md', run_id='run_x'), [e], e)
    assert not (tmp_path / 'final.mp4').exists()


def test_matching_export_is_published(tmp_path):
    from core.pipeline import _package
    from core.trace import Tracer
    e = _entry(tmp_path, b'cut', b'cut')
    _package(tmp_path, Tracer('b.md', run_id='run_x'), [e], e)
    assert (tmp_path / 'final.mp4').read_bytes() == b'cut'


def test_misrendered_overlay_is_judged_by_the_overlay_check_not_as_generated_text():
    plan = two_shot_plan(overlays=[OverlaySpec(overlay_id='o1', text='$4,000 in prizes', start_s=0.5, end_s=1.5)])
    assert unexpected(plan, '£4,000 in prizes').state == 'PASS'           # text:rendered fails it instead
    assert unexpected(plan, '£4,000 in prizes', t=1.9).state == 'FAIL'    # outside the overlay: model-drawn
    assert unexpected(plan, '$4,000 in prizes 50% off').state == 'FAIL'   # extra claim beside the overlay


# ── BUG-18 ───────────────────────────────────────────────────────────────────────────────────────
from core.schemas import CheckResult, EvaluationReport, MediaAsset   # noqa: E402


def _kf_report(plan, shot, *checks):
    from core.evaluation import plan_hash
    return EvaluationReport(kind='keyframe', subject_uri='k.png', subject_sha256='k' * 64, plan_id=plan.plan_id,
                            plan_hash=plan_hash(plan), shot_ids=[shot.shot_id], reference_hashes={},
                            checks=[CheckResult(check_id='technical:decode', family='technical', mandatory=True,
                                                state='PASS'), *checks])


def _ok(cid, family, method='vlm:model'):
    return CheckResult(check_id=cid, family=family, mandatory=True, state='PASS', method=method)


def test_ocr_only_keyframe_evidence_cannot_stand_in_for_vision():
    from creative.production import AssetRejected, validate_report
    plan = two_shot_plan(); shot = plan.shots[0]
    asset = MediaAsset(asset_id='a', shot_id='s1', stage='keyframe', uri='k.png', sha256='k' * 64,
                       actual_media_type='image')
    ocr_only = _kf_report(plan, shot, _ok('text:unintended@s1', 'text', 'ocr'))
    with pytest.raises(AssetRejected, match='composition:subject_visible@s1'):
        validate_report(ocr_only, asset, shot, plan)
    disguised = _kf_report(plan, shot, _ok('composition:subject_visible@s1', 'composition', 'ocr'),
                           _ok('artifact:severe@s1', 'artifact', 'ocr'))
    with pytest.raises(AssetRejected, match='missing mandatory evidence'):
        validate_report(disguised, asset, shot, plan)
    from core.evaluation import asset_required_checks
    required = [_ok(cid, cid.split(':')[0].split('@')[0]) for cid in asset_required_checks(plan,shot,'keyframe')
                if cid != 'technical:decode']
    seen = _kf_report(plan, shot, *required, _ok('text:unintended@s1', 'text', 'ocr'))
    assert validate_report(seen, asset, shot, plan) is seen


# ── BUG-19 ───────────────────────────────────────────────────────────────────────────────────────
def test_mandatory_not_applicable_needs_verified_alternative_coverage():
    from core.schemas import aggregate_state
    na = lambda cover=None: CheckResult(check_id='preservation:logo', family='preservation', mandatory=True,
                                        state='NOT_APPLICABLE', reason='routed',
                                        observed={} if cover is None else {'covered_by': cover})
    ident = lambda state: CheckResult(check_id='identity@s1', family='identity', mandatory=True, state=state,
                                      reason='' if state == 'PASS' else 'unmeasured')
    expected = ['preservation:logo']
    assert aggregate_state([na(), ident('PASS')], expected) == 'NOT_VERIFIED'                 # unjustified
    assert aggregate_state([na(['identity@s9']), ident('PASS')], expected) == 'NOT_VERIFIED'  # names nothing present
    assert aggregate_state([na(['identity@s1']), ident('NOT_VERIFIED')], expected) == 'NOT_VERIFIED'
    assert aggregate_state([na(['identity@s1']), ident('PASS')], expected) == 'PASS'


def test_routed_preservation_names_its_covering_checks():
    from core.requirements import preservation_checks
    from core.schemas import Candidate
    plan = two_shot_plan(identity_ids=['Monogram canvas'])
    cand = Candidate(candidate_id='c', brief_id='b', plan_id='p', asset_uri='x.mp4')
    [c] = preservation_checks(None, plan, 'c', cand)
    assert c.state == 'NOT_APPLICABLE' and c.observed['covered_by'] == ['identity@s1']


# ── BUG-20 ───────────────────────────────────────────────────────────────────────────────────────
def _cut(tmp_path, **over):
    from core.evaluation import EVALUATOR_VERSION, advertisement_inventory, plan_hash, sha256_file
    from core.schemas import Candidate
    plan = two_shot_plan(); f = tmp_path / 'cut.mp4'; f.write_bytes(b'cut bytes')
    cand = Candidate(candidate_id='c', brief_id='b', plan_id='p', asset_uri=str(f), sha256=sha256_file(f))
    rep = EvaluationReport(**{'kind': 'advertisement', 'subject_uri': str(f), 'candidate_id': 'c',
                              'subject_sha256': sha256_file(f), 'plan_id': 'p', 'plan_hash': plan_hash(plan),
                              'evaluator_version': EVALUATOR_VERSION,
                              'expected_checks': advertisement_inventory(plan), **over})
    return rep, cand, plan


@pytest.mark.parametrize('over,reason', [({'subject_sha256': '0' * 64}, 'bytes'), ({'plan_hash': 'other'}, 'plan'),
                                         ({'evaluator_version': 'someone-else/1'}, 'evaluator'),
                                         ({'expected_checks': ['technical:decode']}, 'inventory'),
                                         ({'kind': 'clip'}, 'complete-cut'), ({'candidate_id': 'x'}, 'candidate')])
def test_core_refuses_an_unbound_advertisement_report(tmp_path, over, reason):
    from core.evaluation import validate_advertisement_report
    rep, cand, plan = _cut(tmp_path, **over)
    assert reason in validate_advertisement_report(rep, cand, plan)


def test_core_accepts_a_bound_report_and_the_configured_evaluator_identity(tmp_path):
    from core.evaluation import validate_advertisement_report
    rep, cand, plan = _cut(tmp_path)
    assert validate_advertisement_report(rep, cand, plan) is None
    fixture, cand, plan = _cut(tmp_path, evaluator_version='FIXTURE_EVAL/1')
    assert validate_advertisement_report(fixture, cand, plan) is not None              # not the core evaluator
    assert validate_advertisement_report(fixture, cand, plan, evaluator_version='FIXTURE_EVAL/1') is None


# ── BUG-21 ───────────────────────────────────────────────────────────────────────────────────────
def test_stale_clip_evidence_is_never_reused():
    from core.evaluation import EVALUATOR_VERSION, plan_hash
    from core.requirements import shot_evidence
    from core.schemas import Candidate, ReferenceAsset
    plan = two_shot_plan(motion_requirement='subject', reference_ids=['ref:bag'])
    plan = plan.model_copy(update={'references': [ReferenceAsset(reference_id='ref:bag', uri='bag.png', sha256='r' * 64,
                                                                  approved=True)]})
    cand = Candidate(candidate_id='c', brief_id='b', plan_id='p', asset_uri='x.mp4', assets=[
        MediaAsset(asset_id='m', shot_id='s1', stage='motion', uri='m.mp4', sha256='m' * 64, actual_media_type='video')])
    def clip(**over):
        return EvaluationReport(**{'kind': 'clip', 'subject_uri': 'm.mp4', 'shot_ids': ['s1'], 'plan_id': 'p',
                                   'subject_sha256': 'm' * 64, 'plan_hash': plan_hash(plan),
                                   'evaluator_version': EVALUATOR_VERSION, 'reference_hashes': {'ref:bag': 'r' * 64},
                                   'checks': complete, **over})
    # D2: the complete generated-motion inventory (base, measured anchor, references, identity, action)
    complete = [_ok(cid, fam) for cid, fam in (('technical:decode', 'technical'), ('delivery:aspect', 'delivery'),
                ('delivery:duration', 'delivery'), ('temporal:single_take@s1', 'temporal'),
                ('provenance:reference:ref:bag@s1', 'provenance'), ('identity@s1', 'identity'),
                ('action:s1', 'action'))]
    complete.append(_ok('provenance:keyframe@s1', 'provenance', 'sha256').model_copy(
        update={'observed': {'keyframe_sha256': 'k' * 64}}))
    from core.schemas import aggregate_state
    used = lambda rep: aggregate_state([c for c in shot_evidence(plan, cand, [rep]) if c.check_id.endswith('s1')])
    assert used(clip()) == 'PASS'
    assert used(clip(checks=[c for c in complete if c.check_id != 'provenance:keyframe@s1'])) == 'NOT_VERIFIED'
    for stale in ({'plan_hash': 'old-requirements'}, {'evaluator_version': 'unflat-eval/1.0'},
                  {'reference_hashes': {'ref:bag': 'old' * 16}}, {'reference_hashes': {}}):
        assert used(clip(**stale)) == 'NOT_VERIFIED', stale
