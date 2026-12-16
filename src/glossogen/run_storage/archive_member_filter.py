"""Which files inside a run directory an archive carries.

Two exclusion sets, because they are excluded for different reasons and only one
of them is negotiable. Logs are dropped by default for size: a run's
`_debug.jsonl` is routinely larger than the event log everything is read from.
An export can ask for them back.

Live-state files are dropped always. `stream.json` tells the server a simulation
is running and streaming on a port; `eval_in_progress.json` tells it an
evaluation is mid-flight. Either one inside an imported archive describes work
that is not happening, and the run reads as busy on the machine that imports it.
The server also trusts `stream.json` for the PID it signals when a run is stopped
or deleted and for the address it proxies the event stream from, so an import
leaves these files out too, whoever built the archive.

A hidden file ending in `.pending` or `.tmp` is a write in progress, which a rename
replaces with the finished file, so it is dropped always too.
"""

from pathlib import Path

ALWAYS_EXCLUDED_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        "stream.json",
        "eval_in_progress.json",
        # A derived cache the reader trusts on sight: it carries no key saying which
        # run it was built from, so an imported run inherits another run's summary.
        "run_summary_cache.json",
    }
)

_IN_PROGRESS_SUFFIXES: tuple[str, ...] = (".pending", ".tmp")

LOG_EXCLUDED_NAMES: frozenset[str] = frozenset({"eval_stdout.log"})

LOG_EXCLUDED_SUFFIXES: tuple[str, ...] = (
    "_debug.jsonl",
    "_stdout.log",
    "_start.log",
)


def is_always_excluded(relative_path: Path) -> bool:
    """Return True if ``relative_path`` is, or sits under, a name no archive carries.

    ``relative_path`` is relative to the run directory, as an archive member's name is.
    Case is ignored, because on a case-insensitive filesystem `Stream.json` is read
    back as `stream.json`.
    """
    for part in relative_path.parts:
        if part.casefold() in ALWAYS_EXCLUDED_NAMES:
            return True
    return _is_write_in_progress(name=relative_path.name)


def _is_write_in_progress(name: str) -> bool:
    """Return True for a hidden file that a rename will replace with the finished one."""
    return name.startswith(".") and name.endswith(_IN_PROGRESS_SUFFIXES)


def should_include_in_archive(path: Path, run_dir: Path, include_logs: bool) -> bool:
    """Return True if ``path`` belongs in an archive of ``run_dir``.

    ``include_logs=False`` drops the debug and stdout logs. Live-state files are
    dropped either way. Symlinks are never followed: their targets may be outside
    the run directory and the archive should contain only run-owned files.
    """
    if path.is_symlink():
        return False
    relative = path.relative_to(run_dir)
    if is_always_excluded(relative_path=relative):
        return False

    if include_logs:
        return True

    name = relative.name
    if name in LOG_EXCLUDED_NAMES:
        return False
    for suffix in LOG_EXCLUDED_SUFFIXES:
        if name.endswith(suffix):
            return False
    return True


def included_run_files(run_dir: Path, include_logs: bool) -> list[Path]:
    """Every regular file under ``run_dir`` that an archive of it carries, sorted."""
    return [
        path
        for path in sorted(run_dir.rglob("*"))
        if not path.is_symlink()
        and path.is_file()
        and should_include_in_archive(path=path, run_dir=run_dir, include_logs=include_logs)
    ]
