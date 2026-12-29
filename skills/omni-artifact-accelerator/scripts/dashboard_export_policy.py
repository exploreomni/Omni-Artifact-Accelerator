"""Review a selected migration dashboard placement before collecting static exports.

The caller supplies the original saved presentation and any outstanding protection
from the existing ownership checks. This helper cannot approve edits or sign off a file.
"""
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location(
    'export_chart_inventory', Path(__file__).with_name('custom_chart_inventory.py'))
inventory = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(inventory)

_NATIVE = frozenset({
    'basic', 'bar', 'column', 'line', 'point', 'area', 'pie', 'donut', 'scatter',
    'table', 'omni-table', 'map', 'omni-map', 'heatmap', 'funnel', 'boxplot', 'sankey',
})
_TEXT = frozenset({'inline-text', 'text', 'text_tile', 'rich_text', 'note', 'html'})
_GUIDANCE = {
    'native': 'Check the native chart in each required export.',
    'native_kpi': 'Verify the bound number and any comparison or progress in each export.',
    'vega': 'Verify the exported marks and labels. Review the loss of native drill before conversion.',
    'custom_module': 'Verify the reviewed custom module in each export and check interactions separately.',
    'static_text': 'Check that the annotation remains readable.',
    'markdown_data': 'Keep the original visual and verify its data in each required export.',
    'unsupported': 'Review the saved renderer and its export behavior before sign-off.',
}


def _classify(tile):
    if not isinstance(tile, dict):
        return 'unknown', 'unsupported'
    outer = tile.get('visConfig', {})
    if not isinstance(outer, dict) or not isinstance(outer.get('visConfig', {}), dict):
        return 'unknown', 'unsupported'
    renderer, config = inventory.presentation(tile)
    if not isinstance(renderer, str) or not isinstance(config, dict):
        return 'unknown', 'unsupported'
    if outer.get('chartType') in ('markdown', 'omni-markdown', 'html') and renderer not in inventory.MARKDOWN | {'html'}:
        return 'unknown', 'unsupported'
    if renderer in _TEXT or inventory.markdown_presentation(tile):
        # A Markdown section within a query KPI can replace its actual number.
        # Plain headers have no data binding. Keep dynamic templates under review.
        data = (tile.get('type') in ('query', 'linked') or tile.get('query') is not None
                or renderer == 'omni-kpi' or bool(outer.get('fields')))
        for obj in (tile, config):
            for key in ('text', 'markdown', 'html'):
                value = obj.get(key)
                if isinstance(value, str) and any(token in value.lower() for token in (
                        '{{', '<omni-', '<iframe', '<svg', '<canvas')):
                    data = True
        return renderer, 'markdown_data' if data else 'static_text'
    if renderer == 'omni-kpi':
        sections = config.get('markdownConfig')
        if (isinstance(sections, list) and sections
                and all(isinstance(section, dict) and section.get('type') in ('number', 'comparison', 'progress')
                        for section in sections)
                and sum(section['type'] == 'number' for section in sections) == 1):
            return renderer, 'native_kpi'
        return renderer, 'unsupported'
    if renderer in _NATIVE and 'markdownConfig' not in config:
        return renderer, 'native'
    if renderer in inventory.CODE:
        return renderer, 'vega' if renderer == 'vegalite' else 'custom_module'
    return 'unknown', 'unsupported'


def review(tile, original=None, *, protected=False):
    """Return content-free guidance. A clear preflight still needs actual export evidence."""
    renderer, kind = _classify(tile)
    unchanged = original is not None and inventory.digest(tile) == inventory.digest(original)
    findings = []
    guidance = _GUIDANCE[kind]
    if kind == 'unsupported':
        findings.append('unsupported_renderer')
    if kind == 'markdown_data' and not unchanged:
        findings.append('markdown_chart_requires_review')
        guidance = ('Try a native chart first. If needed, evaluate Vega-Lite on a copy and review '
                    'the loss of native drill before switching.')
    if protected and not unchanged:
        findings.append('protected_tile_changed')
        guidance = 'Preserve the original tile and obtain scoped approval before changing it.'
    return {'renderer': renderer, 'kind': kind, 'findings': findings, 'guidance': guidance}


def layout(state):
    """Map page -> placement -> saved presentation. The empty page key means a flat layout."""
    def require(condition):
        if not condition:
            raise ValueError('ambiguous_dashboard_export_layout')

    def key(value):
        require(isinstance(value, str) and value.strip())
        return value

    require(isinstance(state, dict) and isinstance(state.get('queryPresentations'), dict))
    tiles = state['queryPresentations'].get('data')
    require(isinstance(tiles, dict))
    pages, seen = {}, set()

    def resolve(query_key):
        # A linked presentation owns its renderer. Only follow the link to validate it.
        chain = set()
        while True:
            require(query_key not in chain)
            chain.add(query_key)
            tile = tiles.get(query_key)
            require(isinstance(tile, dict) and tile)
            if tile.get('type') != 'linked':
                return
            query_key = key(tile.get('sourceQueryPresentationKey'))

    def walk(nodes, page='', owner=None):
        require(isinstance(nodes, list))
        for node in nodes:
            require(isinstance(node, dict) and isinstance(node.get('type', ''), str))
            instance = node.get('instanceKey')
            if 'instanceKey' in node:
                require(key(instance) not in seen)
                seen.add(instance)
            metadata = node.get('metadata', {})
            require(isinstance(metadata, dict))
            attached = metadata.get('attachedQueryKey')
            reference = node.get('referenceKey')
            display = node.get('as') in ('chart', 'table', 'metadata')
            bindings = {key(v) for v in (attached, reference) if v is not None}
            if display and ('id' in node or not bindings):
                bindings.add(key(node.get('id')))
            require(len(bindings) <= 1)
            children = node.get('children', [])
            if node.get('type') == 'page':
                require(not page and not owner and not bindings)
                pages[key(instance)] = {}
                walk(children, instance)
                continue
            bound = owner
            if bindings:
                query_key = bindings.pop()
                resolve(query_key)
                # The stack owns the placement. Its title and chart/table children
                # can have independent instance keys or no instance key at all.
                if owner and (display or attached is None):
                    require(query_key == owner)
                elif node.get('as') != 'metadata':
                    pages.setdefault(page, {})[key(instance)] = query_key
                    bound = query_key
            elif not owner and node.get('type') in _TEXT | inventory.MARKDOWN:
                require(_classify(node)[1] == 'static_text')
            walk(children, page, bound)

    walk(state.get('containers'))
    require(pages and ('' not in pages or len(pages) == 1))
    return pages
