"""AU-2 synthetic release probes. No caller-supplied chart, data, module, executable or runtime path."""
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import importlib.util
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ZONE = 'America/Chicago'
PROFILE = {'node','vega','vega-lite','playwright-core','chromium'}


def _require(ok, code):
    if not ok:
        raise ValueError('looker_runtime.' + code)


def _sha(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value)


def _fixture(day, profile, custom):
    days = [(date.fromisoformat(day)+timedelta(days=n)).isoformat() for n in (-1,0,1)]
    rows = [dict(id=str(i),day=d,n=n,instant=d+'T23:30:00Z') for i,(d,n) in enumerate(zip(days,[11,7340,12]))]
    labels = [dict(axis=f'{d.month}/{d.day}/{d.year}',value=f'{r["n"]:,}')
              for r in rows for d in [date.fromisoformat(r['day'])]]
    probe = dict(channel='x',record_id='id',axis_field='day',value_field='n',axis_title='Day',
                 value_title='Count',scale_name='x',data_name='points',mark_name='marks',instant_title='Instant',
                 single_calendar_axis=True)
    if custom:
        probe.update(chart_selector='svg',tooltip_axis='#day',tooltip_value='#count',
                     dom_rows=[dict(mark='#point'+str(i),axis_tick='#tick'+str(i),expected_tick=t['axis'])
                               for i,t in enumerate(labels)])
    return dict(schema_version='chart-probe.v1',data_origin='synthetic',probe=probe,expected_labels=labels,rows=rows,
                query_sha256='0'*64,field_metadata_ref='synthetic-qualified-calendar',
                field_types={'day':'DATE','n':'number','id':'string','instant':'TIMESTAMP'},
                timestamp_zone='UTC',runtime_profile_sha256=profile)


def _spec(rules, fixture, variant):
    ticks = [dict(year=d.year,month=d.month,date=d.day)
             for row in fixture['rows'] for d in [date.fromisoformat(row['day'])]]
    fmt = '%-m/%-d/%Y'
    axis = dict(values=ticks,format=fmt,labelOverlap=False)
    if variant == 'offset':
        axis['labelExpr'] = 'timeFormat(timeOffset("day", datum.value, 1), "%-m/%-d/%Y")'
    spec = dict(data={'name':'points'},width=620,height=180,mark='point',encoding={
        'x':dict(field='day',type='temporal',axis=axis,scale={'nice':False}),
        'y':dict(field='n',type='quantitative',axis=None),
        'tooltip':[dict(field='day',type='temporal',title='Day',format=fmt),
                   dict(field='n',type='quantitative',title='Count',format=',d'),
                   dict(field='instant',type='temporal',title='Instant')]})
    spec = rules.normalize_spec(spec,{'day':'DATE','instant':{'type':'TIMESTAMP','display_zone':'UTC'}})
    if variant == 'early':
        spec['transform'][0]['calculate'] = 'toDate(datum["day"])'
    return spec


def probes(api, custom, profile):
    """Bind the installed date compiler, observer, and synthetic fixture to each isolated request."""
    sources = {name:sha256((HERE/name).read_bytes()).hexdigest() for name in
               ('dashboard_render_custom.mjs','looker_chart_worker.mjs','looker_calendar_probe.mjs')}
    helpers = HERE.parents[1] / 'omni-bi-engineer/scripts/custom_chart_dates.js'
    sources['custom_chart_dates.js'] = sha256(helpers.read_bytes()).hexdigest()
    for day in ('2026-08-14','2026-03-08','2026-11-01'):
        for module in (False,True):
            renderer = 'omni-custom-vis' if module else 'vegalite'
            fixture = _fixture(day,profile,module)
            variants = ('correct',) if day != '2026-08-14' else (
                ('correct','early') if module else ('correct','early','offset'))
            for variant in variants:
                spec = None if module else _spec(api.rules(),fixture,variant)
                chart = dict(tile_key='synthetic',renderer=renderer,query_sha256=fixture['query_sha256'],
                             config_sha256=api.digest([variant,spec,sources]))
                request = next(r for r in custom.requests(fixture,chart,api.digest(fixture),looker=True)
                               if r['zone']==ZONE)
                yield dict(schema_version='looker-runtime-probe.v1',variant=variant,day=day,request=request,
                           sources=sources,fixture=fixture,spec=spec)


def _judge(job, observation, custom, manifest):
    request, fixture, variant = job['request'], job['fixture'], job['variant']
    vega = request['renderer']=='vegalite'
    runtime = observation['runtime']
    version = ('/'.join(manifest[n]['version'] for n in ('vega','vega-lite'))
               if vega else manifest['chromium']['version'])
    _require(observation['request']==request and observation['schema_version']=='chart-render-observation.v1'
             and observation['observed_zone']==ZONE and observation['fallback'] is False
             and observation['drawn_renderer']==request['renderer'] and runtime['version']==version
             and runtime['engine']==('vega-scenegraph' if vega else 'isolated-dom')
             and runtime['profile_sha256']==request['runtime_profile_sha256'], 'unbound_observation')
    _require(observation['instants']==[row['day']+' 23:30:00 UTC' for row in fixture['rows']], 'timestamp_shift')
    indices = request['sample_indices']
    matched = custom.samples_ok(observation,fixture,indices,looker=True)
    labels = {r['day']:t['axis'] for r,t in zip(fixture['rows'],fixture['expected_labels'])}
    if variant == 'early':
        # A broken launch, missing mark or unrelated failure cannot pass a negative control.
        marks = observation['marks']
        _require(not matched and [m['row_index'] for m in marks]==indices
                 and all(custom.number(m['coordinate']) and custom.number(m['axis_coordinate'])
                         and m['coordinate'] < m['axis_coordinate']-0.5 for m in marks)
                 and marks[1]['tooltip']=={'axis':'8/13/2026','value':'7,340'}, 'early_control')
    elif variant == 'offset':
        ticks = observation['ticks']
        corrected = deepcopy(observation)
        corrected['ticks'] = [dict(day=d,label=t) for d,t in labels.items()]
        _require(not matched and custom.samples_ok(corrected,fixture,indices,looker=True)
                 and any(t==dict(day='2026-08-14',label='8/15/2026') for t in ticks), 'offset_control')
    else:
        _require(matched and (not vega or {t['day']:t['label'] for t in observation['ticks']}==labels),
                 'mark_or_label_mismatch')


def qualify(project, operator, api, custom):
    """Call only with an independent isolation broker. Missing coverage never qualifies the runtime."""
    result = dict(status='held', reason='runtime_unavailable', completed=0, observations=[])
    if not api.looker_migration(project):
        return dict(result,reason='looker_dashboard_migration_required')
    if operator is None:
        return result
    try:
        manifest = deepcopy(operator.runtime_manifest())
        _require(type(manifest) is dict and set(manifest)==PROFILE and all(
            type(row) is dict and set(row)=={'version','closure_sha256'} and custom.exact_runtime_version(row['version'])
            and _sha(row['closure_sha256']) for row in manifest.values()), 'unpinned_closure')
        profile = api.digest(manifest)
        result['profile_sha256'] = profile
        spec = importlib.util.spec_from_file_location('_chart_dependency_policy', HERE / 'dependency_review.py')
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
        for job in probes(api,custom,profile):
            _require(custom.diagnostic_input(job['fixture']) is not None
                     and not custom.external_resource(job['spec']), 'synthetic_probe_required')
            binding = dict(operation='looker_synthetic_chart_probe',probe_sha256=api.digest(job),
                           runtime_profile_sha256=profile,timezone=ZONE,network='disabled',credentials='none')
            try:
                binding['dependency_review'] = policy.reviewed_runtime(
                    manifest, operator, purpose='offline_chart_qualification')
            except Exception:
                return dict(result, reason='dependency_review_required')
            # This gate belongs outside this checkout. It owns the executable, package closure and sandbox.
            with operator.reserve_isolated(deepcopy(binding)) as worker:
                reply = worker.run(deepcopy(job))
                _require(reply['binding']==binding and worker.verify_capture(deepcopy(reply)) is True
                         and api.digest(operator.runtime_manifest())==profile, 'unverified_capture')
                _judge(job,reply['observation'],custom,manifest)
                result['observations'].append(api.digest(reply))
                result['completed'] += 1
        _require(result['completed']==9, 'incomplete_probes')
        if operator.mode!='qualified_host':
            return dict(result,status='rehearsal',reason='simulation_only')
        return dict(result,status='verified',reason='synthetic_runtime_only')
    except (OSError,ValueError,AttributeError,KeyError,RuntimeError,TypeError,IndexError,OverflowError):
        return dict(result,reason='runtime_coverage_incomplete')
