"""Build a private planning proposal from verified AI/BI and Omni evidence."""
import hashlib
import importlib.util
from pathlib import Path


HERE = Path(__file__).resolve().parent
TRANSLATOR = HERE.parents[1] / 'omni-artifact-translator/scripts'


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


review = _load(HERE / 'databricks_aibi_review.py')
content = _load(TRANSLATOR / 'databricks_aibi_content.py')
drift = _load(HERE / 'databricks_aibi_drift.py')


def converter_sha256():
    """The trusted host qualifies this revision independently from the selected installation."""
    paths = (HERE / 'databricks_aibi_proposal.py', HERE / 'databricks_aibi_migration.py',
             HERE / 'databricks_aibi_review.py', HERE / 'databricks_aibi_source.py',
             HERE / 'databricks_aibi_drift.py', HERE / 'migration_chat_review.py',
             TRANSLATOR / 'databricks_aibi_capture.py', TRANSLATOR / 'databricks_aibi_content.py')
    return review.digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})


_LOADED = converter_sha256()


def build(current, expected_converter_sha256):
    """Use fresh, independently supplied target metadata. This function has no transport."""
    review.need(_LOADED == converter_sha256() == expected_converter_sha256, 'converter_changed')
    wave, recap, bindings = review.evidence(current)
    files = dict(content=content.build(wave, current['inputs'][1], current['report'],
                                       exclusions=current.get('exclusions')),
                 drift=drift.compare(wave, current['live'], current['publication']))
    status = review.disposition(current, wave, recap, bindings, files)
    proposal = dict(schema_version='migration-proposal.v1', source_platform='databricks_aibi',
                    route=wave['destination'], revision=review.REVISION, converter_sha256=expected_converter_sha256,
                    bindings=bindings, files=files, status=status, production_ready=False, **review.pilot.OFFLINE)
    review.pilot._bytes(proposal)
    review.need(converter_sha256() == _LOADED, 'converter_changed')
    return proposal
