"""Read only an explicitly selected and independently pinned private draft."""
import hashlib
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


flow = _module(HERE / 'databricks_aibi_migration.py')
reader = _module(HERE.parents[1] / 'omni-artifact-translator/scripts/databricks_aibi_capture.py')


def validate_inventory(inventory):
    return reader.validate_inventory(flow.validate_inventory(inventory))


def capture_file(root, relative, expected_sha256, *, source_format, **scope):
    """The host supplies the private folder and reviewed filename. No file chooses another path."""
    flow._need(type(relative) is str and relative and relative not in ('.', '..')
               and not any(c in relative for c in '/\\:\x00') and Path(relative).name == relative
               and relative.casefold().endswith('.json') and flow._pin(expected_sha256)
               and source_format in ('lvdash', 'get_dashboard')
               and (source_format != 'lvdash' or relative.casefold().endswith('.lvdash.json')),
               'approved_local_definition_required')
    path = flow._private(Path(root) / relative)
    raw = flow.register.P.read_bytes(path, reader.MAX_BYTES)
    flow._need(hashlib.sha256(raw).hexdigest() == expected_sha256, 'changed_export')
    inventory = reader.capture(raw, **scope)
    flow._need(inventory['assets'][0]['source_format'] == source_format, 'different_export_type')
    return flow.validate_inventory(inventory)


def combine(inventories):
    """Batch only the already approved, private captures for one workspace."""
    return validate_inventory(reader.combine(inventories))
