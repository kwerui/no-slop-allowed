"""Audited offline re-binding of a paid resume to the same approved routes and terms."""
from copy import deepcopy
import hashlib
import json
import re
import subprocess
from pathlib import Path

from .admission import _canonical, evaluator_fingerprint, admit_creative_config
from .fileops import sha256_file
from .schemas import MediaAsset, Plan

REVIEWED_CHECKERS = {'core/pipeline.py', 'core/clip_checks.py', 'creative/production.py'}


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _write_new(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write('\n')


def _prior_fingerprint(commit):
    """Reconstruct the approved checkout identity using this checkout's line endings."""
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Supply the exact previous code commit')
    current = evaluator_fingerprint()['configuration']
    old = deepcopy(current)
    root = Path(__file__).resolve().parents[1]
    changed = set()
    for rel, digest in current['checker_module_sha256'].items():
        historical = subprocess.check_output(['git','show',f'{commit}:{rel}'],cwd=root,timeout=10)
        present = (root/rel).read_bytes()
        if b'\r\n' in present:
            historical = historical.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
        original = hashlib.sha256(historical).hexdigest()
        old['checker_module_sha256'][rel] = original
        if original != digest:
            changed.add(rel)
    if not changed <= REVIEWED_CHECKERS:
        raise ValueError('Evaluator behavior changed outside reviewed resume/selection orchestration')
    return hashlib.sha256(_canonical(old)).hexdigest(), sorted(changed)


def _rebind(old, old_path, new_path, before, after):
    changed = deepcopy(old)
    for key in ('route_qualifications','approved_audio_sources'):
        for entry in changed.get(key, ()):
            if 'path' in entry:
                target = (old_path.parent / entry['path']).resolve()
                if sha256_file(target) != entry['sha256']:
                    raise ValueError(f'Approved {key} input bytes changed')
                if old_path.parent != new_path.parent and not Path(entry['path']).is_absolute():
                    entry['path'] = str(target)
    count = 0
    for entry in changed['pricing'].values():
        if 'evaluator_fingerprint' not in entry:
            continue
        if entry['evaluator_fingerprint'] != before:
            raise ValueError('Old price record does not bind to the reviewed evaluator')
        entry['evaluator_fingerprint'] = after
        count += 1
    if not count:
        raise ValueError('No evaluator price records to migrate')
    return changed


def _verify_asset(asset, historical, current, previous_fp):
    from creative.production import evaluation_intent, validate_report
    from .evaluation import EVALUATOR_VERSION

    old_shot = next((s for s in historical.shots if s.shot_id == asset.shot_id), None)
    new_shot = next((s for s in current.shots if s.shot_id == asset.shot_id), None)
    def spec(plan):
        return next((s for s in plan.creative_planning['shots'] if s['shot_id'] == asset.shot_id), None)
    def shared_intent(plan):
        planning = plan.creative_planning
        concept = planning['selected_concept']
        return (planning['direction'],planning['capabilities'],
                {k:v for k,v in concept.items() if k != 'shots'})
    globals_excluded = {'shots','creative_planning'}
    if (old_shot is None or old_shot != new_shot or spec(historical) != spec(current)
            or shared_intent(historical) != shared_intent(current)
            or historical.model_dump(exclude=globals_excluded) != current.model_dump(exclude=globals_excluded)
            or asset.stage not in {'keyframe','motion'} or asset.validation != 'PASS'
            or sha256_file(asset.uri) != asset.sha256
            or getattr(asset,'evaluation_intent_hash',None) != evaluation_intent(
                old_shot,historical,evaluator_fp=previous_fp)):
        raise ValueError(f'{asset.shot_id}:{asset.stage}: retained asset or original evaluation binding changed')
    report = validate_report(asset.evaluation, asset, old_shot, historical, version=EVALUATOR_VERSION)
    return new_shot, report


def _provider_evidence(journal, asset, run_id):
    wanted = set(asset.attempt_ids)
    latest = {}
    with journal.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            if row.get('attempt_id') in wanted:
                latest[row['attempt_id']] = row
    operation = f'creative.{asset.stage}:{asset.shot_id}'
    matches = [row for row in latest.values() if row['run_id'] == run_id and row['state'] == 'succeeded'
               and row['endpoint'] == asset.requested_model and row['provider_request_id'] == asset.provider_request_id
               and (row['operation'] == operation or row['operation'].startswith(operation+':'))]
    if len(matches) != 1 or not re.fullmatch(r'[A-Za-z0-9_-]+',matches[0]['attempt_id']):
        raise ValueError('Retained asset has no exact successful provider attempt')
    row = matches[0]
    path = journal.with_name(journal.name+'.responses')/(row['attempt_id']+'.json')
    envelope = _load(path)
    if ('output' not in envelope or envelope.get('version') != 1
            or any(envelope.get(key) != row[key] for key in ('run_id','attempt_id','logical_id','endpoint','operation'))
            or envelope.get('request_id') != row['provider_request_id']):
        raise ValueError('Retained asset response does not match its provider journal')
    return {'attempt_id':row['attempt_id'],'sha256':sha256_file(path)}


def prepare(brief_dir, old_path, new_path, receipt_path, previous_commit, retained_ids, *, previous_migration=None):
    from .entry import exclusive_pilot

    journal = brief_dir.parent/'.provider-journal.jsonl'
    if not journal.is_file():
        raise ValueError('Original durable journal required')
    with exclusive_pilot(journal):
        return _prepare(brief_dir,old_path,new_path,receipt_path,previous_commit,retained_ids,journal,previous_migration)


def _prepare(brief_dir, old_path, new_path, receipt_path, previous_commit, retained_ids, journal, previous_migration):
    checkpoint = brief_dir/'plan-checkpoint.json'
    doc = _load(checkpoint)
    prior = _load(brief_dir/'traces.json')
    binding = doc['resume_binding']
    if (prior['run_id'] != doc['run_id'] or
            prior['state'] == 'ACCEPTED' or binding['production_inputs']['creative_config'] != sha256_file(old_path)):
        raise ValueError('Migration requires the original unfinished run and pinned configuration')
    predecessor = None
    prior_retained = {}
    if prior['resume_binding'] != binding:
        if previous_migration is None:
            raise ValueError('Prior migrated trace requires its original migration receipt')
        previous = _load(previous_migration)
        previous_sha = sha256_file(previous_migration)
        if (previous_sha != prior.get('resume_migration_sha256') or previous['run_id'] != doc['run_id']
                or previous['plan_id'] != doc['plan']['plan_id'] or previous['old_binding'] != binding
                or previous['new_binding'] != prior['resume_binding']
                or not any(sha256_file(path) == previous['checkpoint_sha256']
                           for path in (checkpoint,*brief_dir.glob('plan-checkpoint.before-amendment-*.json')))):
            raise ValueError('Prior migrated trace does not match its receipt and archived checkpoint')
        _verify_journal_prefix(journal,previous)
        predecessor = {'path':str(previous_migration.resolve()),'sha256':previous_sha}
        prior_retained = {row['asset']['asset_id']:row['asset'] for row in previous['retained']}
    before, changed = _prior_fingerprint(previous_commit)
    after = evaluator_fingerprint()['fingerprint']
    new = _rebind(_load(old_path),old_path,new_path,before,after)
    current = Plan.model_validate(doc['plan'])
    if not re.fullmatch(r'run_[a-zA-Z0-9]+',doc['run_id']):
        raise ValueError('Original run ID and durable journal required')
    from creative.media import fingerprint
    cache = brief_dir/'work'/doc['run_id']/('creative-'+fingerprint([current.plan_id,None,None])[:20])/'production.json'
    assets = [MediaAsset.model_validate(a) for a in _load(cache)['assets']]
    archives = [{ 'path':str(path.resolve()), 'sha256':sha256_file(path), 'document':_load(path)}
                for path in brief_dir.glob('plan-checkpoint.before-amendment-*.json')]
    retained = []
    for ident in retained_ids:
        if ident in prior_retained:
            # Production may have refreshed the cached report against the prior migrated
            # plan. Rebind from the original snapshot, never from that mutable cache row.
            asset = MediaAsset.model_validate(prior_retained[ident])
        else:
            asset, = [a for a in assets if a.asset_id == ident]
        from .evaluation import plan_hash
        history, = [a for a in archives if a['document']['run_id'] == doc['run_id']
                    and plan_hash(Plan.model_validate(a['document']['plan'])) == asset.evaluation['plan_hash']]
        _verify_asset(asset,Plan.model_validate(history['document']['plan']),current,before)
        retained.append({'asset':asset.model_dump(mode='json'),'history':{k:history[k] for k in ('path','sha256')},
                         'provider_evidence':_provider_evidence(journal,asset,doc['run_id'])})
    _write_new(new_path,new)
    new_binding = {**binding,'production_inputs':{**binding['production_inputs'],'creative_config':sha256_file(new_path)}}
    _write_new(receipt_path,{'version':1,'run_id':doc['run_id'],'plan_id':current.plan_id,
        'checkpoint_sha256':sha256_file(checkpoint),'journal_prefix_bytes':journal.stat().st_size,
        'journal_prefix_sha256':sha256_file(journal),'old_binding':binding,'new_binding':new_binding,
        'old_config':str(old_path.resolve()),'new_config':str(new_path.resolve()),
        'previous_code_commit':previous_commit,'previous_evaluator':before,'current_evaluator':after,
        'reviewed_checker_changes':changed,'retained':retained,
        **({'previous_migration':predecessor} if predecessor else {})})


def _verify_journal_prefix(journal, receipt):
    remaining = receipt['journal_prefix_bytes']
    if type(remaining) is not int or remaining < 1:
        raise ValueError('Original journal prefix is required')
    sha = hashlib.sha256()
    with journal.open('rb') as stream:
        while remaining:
            block = stream.read(min(remaining,1024*1024))
            if not block:
                raise ValueError('Original journal was truncated')
            sha.update(block)
            remaining -= len(block)
    if sha.hexdigest() != receipt['journal_prefix_sha256']:
        raise ValueError('Original journal history changed')


def validate(receipt_path, brief_dir, binding, trace):
    """Called under the paid journal/workspace locks before any production work."""
    receipt = _load(receipt_path)
    checkpoint = brief_dir/'plan-checkpoint.json'
    doc = _load(checkpoint)
    old_path, new_path = (Path(receipt[key]) for key in ('old_config','new_config'))
    old, new = receipt['old_binding'], receipt['new_binding']
    before, after = receipt['previous_evaluator'], receipt['current_evaluator']
    allowed_trace = trace['resume_binding'] in (old,new)
    predecessor = receipt.get('previous_migration')
    if not allowed_trace and predecessor:
        previous_path = Path(predecessor['path'])
        if sha256_file(previous_path) == predecessor['sha256'] == trace.get('resume_migration_sha256'):
            previous = _load(previous_path)
            allowed_trace = (previous['old_binding'] == old and previous['new_binding'] == trace['resume_binding']
                             and previous['run_id'] == doc['run_id'] and previous['plan_id'] == receipt['plan_id'])
    if (receipt['version'] != 1 or receipt['run_id'] != doc['run_id'] or trace['run_id'] != doc['run_id']
            or doc['resume_binding'] != old or binding != new or not allowed_trace
            or sha256_file(checkpoint) != receipt['checkpoint_sha256']
            or sha256_file(old_path) != old['production_inputs']['creative_config']
            or sha256_file(new_path) != new['production_inputs']['creative_config']
            or {**old,'production_inputs':{**old['production_inputs'],'creative_config':sha256_file(new_path)}} != new
            or evaluator_fingerprint()['fingerprint'] != after
            or _prior_fingerprint(receipt['previous_code_commit']) != (before,receipt['reviewed_checker_changes'])
            or _load(new_path) != _rebind(_load(old_path),old_path,new_path,before,after)):
        raise ValueError('Resume migration does not match the original run, reviewed code and exact configuration')
    admit_creative_config(new_path)
    journal = brief_dir.parent/'.provider-journal.jsonl'
    _verify_journal_prefix(journal,receipt)
    current = Plan.model_validate(doc['plan'])
    if current.plan_id != receipt['plan_id']:
        raise ValueError('Original plan ID changed')
    retained = {}
    from .evaluation import plan_hash
    from creative.production import _interval_check_id, evaluation_intent
    for row in receipt['retained']:
        asset = MediaAsset.model_validate(row['asset'])
        if _provider_evidence(journal,asset,doc['run_id']) != row['provider_evidence']:
            raise ValueError('Approved provider evidence changed')
        history = Path(row['history']['path']).resolve()
        if history.parent != brief_dir.resolve() or not history.name.startswith('plan-checkpoint.before-amendment-'):
            raise ValueError('Historic plan must be inside this run')
        if sha256_file(history) != row['history']['sha256']:
            raise ValueError('Historical plan checkpoint changed')
        historical_doc = _load(history)
        if historical_doc['run_id'] != doc['run_id'] or historical_doc['resume_binding'] != old:
            raise ValueError('Historical plan belongs to another run')
        historical = Plan.model_validate(historical_doc['plan'])
        shot, report = _verify_asset(asset,historical,current,before)
        # Recompute the selector. A measured ending still carries the original exact
        # source hash, tick and FPS, which the renderer rechecks against the new selection.
        checks = [c for c in report.checks if c.check_id != _interval_check_id(shot)]
        updated = report.model_copy(update={'plan_hash':plan_hash(current),'checks':checks})
        key = (asset.shot_id,asset.stage)
        if key in retained:
            raise ValueError('Duplicate retained shot stage')
        retained[key] = asset.model_copy(update={'evaluation':updated.model_dump(mode='json'),
            'evaluation_intent_hash':evaluation_intent(shot,current),
            'resume_evidence_origin':{'report_id':report.report_id,'plan_hash':report.plan_hash,
                                      'evaluator_fingerprint':before}})
    for (sid,stage), asset in retained.items():
        if stage == 'motion' and ((anchor := retained.get((sid,'keyframe'))) is None
                or asset.keyframe_asset_id != anchor.asset_id or list(asset.source_hashes) != [anchor.sha256]):
            raise ValueError('Retained motion requires its exact retained anchor')
    return doc['plan'], retained


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('brief-dir','old-config','new-config','receipt'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--previous-commit',required=True)
    parser.add_argument('--previous-migration',type=Path)
    parser.add_argument('--retain',action='append',default=[])
    args = parser.parse_args()
    prepare(args.brief_dir,args.old_config,args.new_config,args.receipt,args.previous_commit,args.retain,
            previous_migration=args.previous_migration)


if __name__ == '__main__':
    main()
