"""Bounded, redacted pilot measurements. Never a substitute for stage or write evidence."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
from statistics import median
import time

_spec = importlib.util.spec_from_file_location('progress_project', Path(__file__).with_name('analyst_project.py'))
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)
FILE = 'evidence/migration-progress.json'
EVENTS = {'requested', 'qualified', 'user_wait', 'tool_wait', 'blocked', 'failed', 'rate_limited',
          'poll', 'result_checked', 'saved_verified', 'finished', 'resumed', 'progress'}
STEPS = {'discovery', 'access', 'mapping', 'query', 'design', 'save', 'readback', 'import', 'review'}


def _state(root, project):
    path = root / FILE
    if not path.exists():
        return {'version': 1, 'route_id': project['migration_route']['route_id'], 'events': []}
    state = P.read_json(P.relative_file(root, FILE))[0]
    P.need(state['route_id'] == project['migration_route']['route_id'], 'migration.progress_changed')
    return state


def record(root, event, step, *, inputs=None, seconds=0, code=None, now=None):
    root, project = P.load_project(root)
    P.need(project.get('migration_route') and event in EVENTS and step in STEPS, 'migration.progress_event')
    P.need(type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0
           and (code is None or (type(code) is int and 100 <= code <= 599)), 'migration.progress_fields')
    with P.local_file_lock(root / 'evidence/.progress.lock', single_link=True):
        state = _state(root, project)
        events = state['events']
        at = time.time() if now is None else now
        P.need(len(events) < 4096 and (not events or events[-1]['at'] <= at), 'migration.progress_order')
        key = P.digest(P.canonical([state['route_id'], step, inputs]))
        events.append(dict(event=event, step=step, at=at, seconds=seconds, code=code, fingerprint=key))
        P.write_json(root / FILE, state, replace=(root / FILE).exists())
        return summarize(events, at, route=project['migration_route'])


def summarize(events, now, *, route=None):
    first = {}
    failures = {}
    for row in events:
        event = row['event']
        first.setdefault(event, row['at'])
        if event in ('failed', 'blocked', 'rate_limited'):
            k = row['fingerprint'], row['code'], event
            failures[k] = failures.get(k, 0) + 1
    begin = first.get('requested', events[0]['at'] if events else now)
    def elapsed(event, start=begin):
        return first[event] - start if start is not None and event in first and first[event] >= start else None
    result = {'request_to_result': elapsed('result_checked'),
            'qualified_to_result': elapsed('result_checked', first.get('qualified')),
            'saved_after': elapsed('saved_verified'), 'end_to_end': elapsed('finished'),
            'blocked': 'blocked' in first, 'failed': 'failed' in first,
            'progress_due': now - begin >= 300 and 'result_checked' not in first and 'progress' not in first,
            'retries': sum(n - 1 for n in failures.values()),
            **{key: sum(r['seconds'] for r in events if r['event'] == key) for key in ('user_wait', 'tool_wait')}}
    if (route or {}).get('pilot_review') == 'sigma-tabs-v1':
        # The first query can follow substantial setup. A missing request time
        # must never turn that first event into a zero-second success.
        requested = first.get('requested')
        outcome = next((r['event'] for r in events if r['event'] in ('blocked', 'result_checked')), None)
        latency = elapsed(outcome, requested)
        within_target = latency <= 300 if latency is not None else None
        if requested is not None and outcome is None and now - requested > 300:
            within_target = False
        result.update(request_to_result=elapsed('result_checked', requested),
                      request_to_blocker=elapsed('blocked', requested), first_outcome=outcome,
                      within_target=within_target,
                      progress_due=(requested is not None and now - requested >= 300
                                    and outcome is None and 'progress' not in first))
    return result


def check_retry(root, step, inputs):
    root, project = P.load_project(root)
    state = _state(root, project)
    key = P.digest(P.canonical([state['route_id'], step, inputs]))
    counts = {}
    for row in state['events']:
        if row['fingerprint'] != key:
            continue
        if row['event'] in ('failed', 'blocked', 'rate_limited'):
            k = row['event'], row['code']
            counts[k] = counts.get(k, 0) + 1
            P.need(counts[k] < (3 if k[0] == 'rate_limited' else 2),
                   'migration.repeated_' + step + '_failure_review_prerequisite_before_retry')


def report(roots):
    runs, seen, seconds = [], set(), []
    for root in roots:
        root, project = P.load_project(root)
        route = project.get('migration_route', {})
        P.need((route.get('express') or route.get('pilot_review') == 'sigma-tabs-v1')
               and project['id'] not in seen, 'migration.unique_pilot_runs_required')
        seen.add(project['id'])
        run = summarize(_state(root, project)['events'], time.time(), route=route)
        runs.append(run)
        # Keep the existing qualification median comparable for single-query runs.
        if route.get('express') and run['qualified_to_result'] is not None:
            seconds.append(run['qualified_to_result'])
    result = dict(runs=runs, checked=len(seconds), failed=sum(r['failed'] for r in runs),
                  blocked=sum(r['blocked'] for r in runs), pilot_sample=len(seconds) >= 10,
                  median_seconds=median(seconds) if seconds else None, target_seconds=300,
                  evidence='reported timings only')
    guided = [run for run in runs if 'first_outcome' in run]
    if guided:
        result['from_request'] = {
            'blocked_first': sum(run['first_outcome'] == 'blocked' for run in guided),
            'checked_first': sum(run['first_outcome'] == 'result_checked' for run in guided),
            'checked_after_blocker': sum(run['first_outcome'] == 'blocked' and run['request_to_result'] is not None
                                         for run in guided),
            'pending': sum(run['first_outcome'] is None for run in guided),
            'within_target': sum(run['within_target'] is True for run in guided),
            'outside_target': sum(run['within_target'] is False for run in guided),
            'unmeasured': sum(run['within_target'] is None for run in guided),
        }
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('projects', nargs='+')
    parser.add_argument('--event', choices=sorted(EVENTS))
    parser.add_argument('--step', choices=sorted(STEPS))
    parser.add_argument('--seconds', type=float, default=0)
    parser.add_argument('--at', help='ISO instant with UTC offset, for an earlier request or observation')
    args = parser.parse_args()
    if args.event:
        P.need(len(args.projects) == 1 and args.step, 'migration.single_event')
        instant = datetime.fromisoformat(args.at) if args.at else datetime.now(timezone.utc)
        P.need(instant.utcoffset() is not None and instant.timestamp() <= time.time(), 'migration.event_time')
        result = record(args.projects[0], args.event, args.step, seconds=args.seconds, now=instant.timestamp())
    else:
        result = report(args.projects)
    print(json.dumps(result, sort_keys=True))
