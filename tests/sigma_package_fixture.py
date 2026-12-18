"""Private worker for sigma_package_journey.py. Only a fresh, pinned synthetic run.

Run in the approved converter interpreter, separate from OAA and DMA. The test
caller cannot supply a saved run, ledger, source, target, actor, or provider.
"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

FILES = {
    'retail-supported.json': 'b390abb15c0f4e906e3b0878536d204d8f453c484f6dd2e8ba85b5fee9e8727d',
    'target.json': '22b4cf4714e1aa424464ee61c76d2391c484f8508016e0bd6bb33cdab19724c8',
}
METHODS = ('inspect_sigma_review', 'qualify_sigma_review', 'present_sigma_review', 'verify_and_consume_sigma_review',
           'resume_sigma_review', 'prepare_sigma_package', 'verify_sigma_package')


def examples(checkout):
    result = []
    for name, pin in FILES.items():
        path = checkout / 'examples' / name
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 1024 * 1024:
            raise ValueError('Use the reviewed converter examples')
        raw = path.read_bytes().replace(b'\r\n', b'\n')
        if sha256(raw).hexdigest() != pin:
            raise ValueError('Unexpected converter fixture bytes')
        result.append(raw)
    return result


def offline(event, args):
    if event.startswith('socket.') or event == 'builtins.input':
        raise RuntimeError('The rehearsal cannot prompt or use the network')


def serve(checkout, route, scenario, work):
    from omni_migrator.prepush import session
    from omni_migrator.prepush.mcp_review import ReviewGrant, bind_mcp_review_host
    from omni_migrator.prepush.source_protocol import capabilities

    trusted = checkout / 'packages/omnikit-migration-engine/src/omni_migrator/prepush/session.py'
    if Path(session.__file__).resolve() != trusted or scenario not in ('accept', 'reject', 'request_changes', 'deny'):
        raise ValueError('Wrong converter or scenario')
    source, target = examples(checkout)
    for name, data in [('source.json', source), ('target.json', target)]:
        with (work / name).open('xb') as stream:
            stream.write(data)
    run = session.Session.initialize(work / 'backend', work / 'source.json', work / 'target.json', synthetic=True)
    run.choose(route)
    assignment = session.digest([str(run.root), session.digest(run.events()[0])])
    expected = session.digest(run.proposal())
    decision = 'accept' if scenario == 'deny' else scenario

    class SyntheticDesktop:
        """Only the exact pinned synthetic proposal in this throwaway session."""
        active = None
        shown = 0
        denials = 0

        def assign(self, scope):
            assert scope['route'] == route and scope['source_sha256'] == run.state()['source_sha256']
            assert scope['target_sha256'] == run.state()['target_sha256']
            actions = {'review', 'verify'} if scenario == 'deny' else {'review', 'verify', 'prepare'}
            self.active = ReviewGrant(
                'fixture-only', 'synthetic-session', 'synthetic-assignment', assignment,
                assignment, pin, session.digest(scope), True, frozenset(actions), int(time.time()) + 900,
                'Sample retail data', 'Sample workspace', '2025-11-25', {'elicitation': {'form': {}}}, 524288)

        def exchange(self, session_ref, request, deadline):
            assert not self.shown and session_ref == self.active.session_ref and time.time() < deadline
            assert request['method'] == 'elicitation/create' and request['jsonrpc'] == '2.0'
            prompt = request['params']['message']
            assert prompt.startswith('Practice review')
            display = json.loads(prompt[prompt.index('{'):])
            assert session.digest(display['proposal']) == expected
            assert session.digest(display['scope']) == self.active.scope_sha256
            self.shown += 1
            labels = {'accept': 'Accept proposal', 'reject': 'Reject proposal', 'request_changes': 'Request changes'}
            return dict(jsonrpc='2.0', id=request['id'], result=dict(action='accept', content={'decision': labels[decision]}))

    pin = capabilities()['implementation_sha256']
    provider = SyntheticDesktop()
    with closing(sqlite3.connect(work / 'ledger.sqlite')) as db:
        def reopen():
            return bind_mcp_review_host(
                run.root, active_session=lambda: provider.active, exchange=provider.exchange,
                ledger=db, run_ref=assignment, converter_sha256=pin,
                requirements='contracts/visual.json', target_context='inputs/target.json')

        host = reopen()
        for raw in sys.stdin.buffer:
            name, args = json.loads(raw)
            if name == 'assign_sample':
                assert provider.active is None
                provider.assign(args[0])
                result = True
            elif name == 'reopen':
                host = reopen()
                result = len(list(run.root.glob('package-*')))
            elif name == 'finished':
                state = session.Session(run.root).state()
                assert state['chat_review']['synthetic'] and not state['package'] and not state['review']
                assert (scenario == 'accept') == bool(state.get('chat_package'))
                assert provider.shown == 1 and (scenario == 'deny') == bool(provider.denials)
                assert db.execute('SELECT count(*) FROM sigma_reviews').fetchone() == (1,)
                assert len(list(run.root.glob('package-*'))) == int(scenario == 'accept')
                print('true', flush=True)
                return
            elif name in METHODS:
                try:
                    result = getattr(host, name)(*args)
                except ValueError as exc:
                    if scenario != 'deny' or name != 'prepare_sigma_package' or str(exc) != 'assignment_required':
                        raise
                    provider.denials += 1
                    result = None
            else:
                raise ValueError('Unknown test action')
            print(json.dumps(result), flush=True)


if __name__ == '__main__':
    if not (sys.flags.isolated and sys.dont_write_bytecode and __debug__ and len(sys.argv) == 4):
        raise SystemExit('Use the isolated synthetic journey launcher.')
    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix='fixture-') as folder:
        serve(Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(folder))
