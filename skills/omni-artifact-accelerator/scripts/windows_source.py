"""Windows implementation of the reviewed, fixed source CLI invocation contract."""
from contextlib import contextmanager
from functools import partial
import hashlib
import importlib.util
from pathlib import Path
import re
import tempfile


def _load(name):
    spec = importlib.util.spec_from_file_location("source_" + name, Path(__file__).with_name(name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


files = _load("windows_files")
executor = _load("windows_process")


def pinned_file(path, expected, executable=False):
    if (type(path) is not str or not Path(path).is_absolute()
            or type(expected) is not str or not re.fullmatch("[a-f0-9]{64}", expected)):
        raise ValueError("source.absolute_pinned_path_required")
    selected = files.no_links(path)
    data = files.read_path(selected, 256 * 1024**2)
    if not data or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("source.runtime_pin_changed")
    if executable and (selected.suffix.lower() != ".exe" or not data.startswith(b"MZ")):
        raise ValueError("source.pinned_native_executable_required")


def command(environment):
    script = environment["OAA_OMNI_CLI_PATH"]
    interpreter = environment.get("OAA_OMNI_RUNTIME_PATH")
    pinned_file(script, environment["OAA_OMNI_CLI_SHA256"], executable=not interpreter)
    if interpreter or environment.get("OAA_OMNI_RUNTIME_SHA256"):
        pinned_file(interpreter, environment.get("OAA_OMNI_RUNTIME_SHA256"), executable=True)
        if Path(script).suffix.lower() != ".py":
            raise ValueError("source.pinned_python_entrypoint_required")
        return [interpreter, "-X", "utf8", script]
    return [script]


def runner(runtime):
    image = runtime.get("interpreter") or runtime["executable"]
    return partial(executor.run, expected_sha256=image["sha256"], max_stderr=65536)


@contextmanager
def private_home(*, prefix, dir):
    with tempfile.TemporaryDirectory(prefix=prefix, dir=dir) as temporary:
        directory = files.no_links(Path(temporary) / "home")
        files.mkdir_private(directory)
        yield str(directory)


def environment(home):
    return dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                          "TMP", "TEMP", "TMPDIR", "XDG_CONFIG_HOME"), str(home))
