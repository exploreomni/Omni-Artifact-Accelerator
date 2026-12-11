"""Resolve captured Looker display layers; retain each original value and source locator."""
from copy import deepcopy


def path_at(base, key):
    return base + '/' + str(key).replace('~', '~0').replace('/', '~1')


def leaves(path, value):
    if isinstance(value, (dict, list)) and value:
        members = value.items() if isinstance(value, dict) else enumerate(value)
        for key, child in members:
            yield from leaves(path_at(path, key), child)
    else:
        yield path, value


def layers(query, element, merge=None):
    result = []
    for name, obj in [('query', query), ('merge', merge), ('result_maker', element.get('result_maker')), ('element', element)]:
        if isinstance(obj, dict) and 'vis_config' in obj:
            result.append((name, obj['vis_config']))
    return result


def merge_settings(base, override):
    """Nested keyed options overlay by member. Arrays and explicit empty containers replace."""
    if isinstance(base, dict) and isinstance(override, dict) and override:
        result = dict(base)
        for key, value in override.items():
            result[key] = merge_settings(base.get(key), value)
        return result
    return deepcopy(override)


def resolved_config(query, element, merge=None):
    result = {}
    for _, cfg in layers(query, element, merge):
        if isinstance(cfg, dict):
            # An empty visualization layer supplies no per-setting override.
            for key, value in cfg.items():
                result[key] = merge_settings(result.get(key), value)
    return result
