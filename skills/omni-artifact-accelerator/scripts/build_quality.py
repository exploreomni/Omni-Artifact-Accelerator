"""Local App source preflight for guided freezes. No evaluation or network access.

Only the trusted host can supply a syntax and navigation checker. Agent-provided
data, settings and a successful source check confer no execution authority.
"""
from html.parser import HTMLParser
from pathlib import Path


class _Markup(HTMLParser):
    """Detect when source requires a qualified checker. Never interpret JavaScript."""

    def __init__(self):
        super().__init__()
        self.active = False
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        if tag == 'script':
            self.in_script = True
        if tag in {'script', 'a', 'area', 'form', 'iframe', 'object', 'embed', 'base'}:
            self.active = True
        for name, _ in attrs:
            if name.startswith('on') or name in {'href', 'xlink:href', 'formaction', 'action', 'srcdoc', 'http-equiv'}:
                self.active = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_script = False


def _hold(reason, action, *, failed=False):
    return {'status': 'blocked' if failed else 'pending', 'reason_code': reason, 'next_action': action,
            'frozen': False, 'publication_authorized': False}


def app_preflight(root, project, artifacts, selected_html, P, *, checker=None):
    """Check final, pinned output before preserving a new automatic iteration.

    A qualified host must verify all scripts (including modules and handlers)
    and navigation against its reviewed policy on the bound bytes. It must
    return no source, user information or diagnostics from a parser.
    """
    if 'app' not in project['surfaces']:
        return None
    paths = [name for name in artifacts if Path(name).suffix.lower() in ('.html', '.htm')]
    P.need(paths and (not selected_html or selected_html in paths), 'net_new_selected_app_html_required')
    active = any(Path(name).suffix.lower() in ('.js', '.mjs', '.cjs') for name in artifacts)
    for name in paths:
        raw = P.read_bytes(P.relative_file(root, name), 2 * 1024 * 1024)
        P.need(P.digest(raw) == artifacts[name], 'candidate changed before source validation')
        parser = _Markup()
        try:
            parser.feed(raw.decode('utf-8'))
            parser.close()
        except (UnicodeError, AssertionError, ValueError):
            return _hold('app_markup_invalid', 'Repair the generated App markup and check it again.', failed=True)
        if parser.in_script or parser.rawdata:
            return _hold('app_markup_incomplete', 'Complete the unfinished App markup or script tag.', failed=True)
        active = active or parser.active
    if not active:
        return None

    # Bind to the entire set, including supporting settings and presentations.
    binding = {'schema_version': 1, 'policy': 'app-static-v1', 'project_id': project['id'],
               'artifacts': dict(artifacts)}
    expected = P.digest(P.canonical(binding))
    if checker is None:
        host = P.routing_helper('stage_gates')._host_provider_context.get()
        checker = getattr(host, 'check_app_source', None)
    pending = _hold('app_checker_pending', 'Keep this build. Resume with an approved static checker for script syntax and navigation.')
    if not callable(checker):
        return pending
    try:
        result = checker(binding)
    except Exception:
        # A host exception can include a private path or source fragment.
        return pending
    if type(result) is not dict or result.get('binding_sha256') != expected:
        return pending
    if result.get('syntax') == 'failed':
        return _hold('app_syntax_invalid', 'Correct the syntax in the generated script before review.', failed=True)
    if result.get('navigation') == 'blocked':
        return _hold('app_navigation_unreviewed', 'Remove unreviewed navigation or obtain the required destination review.', failed=True)
    if result.get('syntax') != 'passed' or result.get('navigation') != 'reviewed':
        return pending
    return None
