"""Read a portable, declarative test-bridge case from TOML."""

from dataclasses import dataclass, field
import keyword
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import tomllib


@dataclass(frozen=True)
class Case:
    root: Path
    base: list[Path]
    head: list[Path]
    top: str | None
    entity: str
    file: str
    callable: str
    sources: list[Path]
    observed_accepts: list[int] = field(default_factory=list)


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SEGMENT = r"[A-Za-z_][A-Za-z0-9_]*(?:\[(?:[0-9]+)?\])*"
_ENTITY = re.compile(rf"{_SEGMENT}(?:\.{_SEGMENT})*")


def _table(value: object, label: str, required: set[str], optional: set[str]) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a TOML table")
    missing = required - value.keys()
    if missing:
        raise ValueError(f"{label} is missing: {', '.join(sorted(missing))}")
    extra = value.keys() - required - optional
    if extra:
        raise ValueError(f"{label} has unknown keys: {', '.join(sorted(extra))}")
    return value


def _file(root: Path, value: object, label: str) -> Path:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError(f"{label} must be a nonempty project-relative filename")
    path = PurePosixPath(value)
    if path.is_absolute() or PureWindowsPath(value).drive or "\\" in value or ".." in path.parts:
        raise ValueError(f"{label} must be a project-relative path with forward slashes: {value!r}")
    absolute = root / path
    try:
        resolved = absolute.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"{label} cannot resolve {value!r}: {exc}") from exc
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f"{label} must be a regular file inside the case root: {value!r}")
    return resolved


def _files(root: Path, values: object, label: str, *, required: bool) -> list[Path]:
    if not isinstance(values, list) or (required and not values):
        raise ValueError(f"{label} must be {'a nonempty list' if required else 'a list'} of files")
    paths = [_file(root, value, label) for value in values]
    if len(paths) != len(set(paths)):
        raise ValueError(f"{label} contains duplicate files")
    return paths


def _name(value: object, pattern: re.Pattern, label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def load(case_file: Path) -> Case:
    """Resolve existing files from the directory containing the supplied case."""
    case_path = Path(case_file).resolve()
    root = case_path.parent
    try:
        with case_path.open('rb') as stream:
            raw = tomllib.load(stream)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read case file {case_path}: {exc}") from exc
    _table(raw, "case", {"input", "consumer"}, set())
    inputs = _table(raw["input"], "input", {"base", "head"}, {"top"})
    consumer = _table(raw["consumer"], "consumer", {"entity", "file", "callable", "sources"}, {"observed_accepts"})
    target = _file(root, consumer["file"], "consumer.file")
    if target.suffix != '.py':
        raise ValueError("consumer.file must name an existing Python test module")
    if root / PurePosixPath(consumer["file"]) != target:
        raise ValueError("consumer.file and its parent directories must not be symlinks")
    helper = _name(consumer["callable"], _IDENTIFIER, "consumer.callable")
    if keyword.iskeyword(helper):
        raise ValueError("consumer.callable must be a Python function name")
    observations = consumer.get("observed_accepts", [])
    if not isinstance(observations, list) or any(type(v) is not int or v < 0 for v in observations):
        raise ValueError("consumer.observed_accepts must be a list of unsigned integers")
    return Case(
        root=root,
        base=_files(root, inputs["base"], "input.base", required=True),
        head=_files(root, inputs["head"], "input.head", required=True),
        top=_name(inputs["top"], _IDENTIFIER, "input.top") if "top" in inputs else None,
        entity=_name(consumer["entity"], _ENTITY, "consumer.entity"),
        file=target.relative_to(root).as_posix(),
        callable=helper,
        sources=_files(root, consumer["sources"], "consumer.sources", required=False),
        observed_accepts=sorted(set(observations)),
    )


# Match the compiler's pre-Perl scanner, including its handling of comments.
# Read with newline="" to keep the same token boundaries for CRLF/CR inputs.
_PP_TOKEN = re.compile(r"/\*.*?\*/|//.*?$|(?P<perl><%)|(?P<include>`include)", re.DOTALL | re.MULTILINE)
_PP_INCLUDE = re.compile(r'`include[ \t]+(?:"([^\r\n]+)"|<([^\r\n]+)>)')


def validate_sources(files: list[Path], root: Path | None = None) -> list[Path]:
    """Return the sorted local source closure, with no external include search paths."""
    if not files:
        raise ValueError("At least one SystemRDL source file is required")
    paths = [Path(p).absolute() for p in files]
    boundary = root.resolve() if root is not None else Path(os.path.commonpath([p.parent for p in paths])).resolve()
    seen: set[Path] = set()
    active: set[Path] = set()

    def visit(path: Path) -> None:
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Cannot resolve RDL source {path}: {exc}") from exc
        if not resolved.is_relative_to(boundary) or not resolved.is_file():
            raise ValueError(f"RDL source is outside the case or is not a regular file: {path}")
        if resolved != Path(os.path.abspath(path)):
            raise ValueError(f"Symlink in RDL source path: {path}")
        if resolved in active:
            raise ValueError(f"Circular RDL include: {path}")
        if resolved in seen:
            return
        active.add(resolved)
        with resolved.open("r", encoding="utf-8", newline="") as stream:
            source = stream.read()
        for token in _PP_TOKEN.finditer(source):
            if token.lastgroup == "perl":
                raise ValueError(f"Embedded Perl is unsupported in RDL source {resolved.name}")
            if token.lastgroup != "include":
                continue
            match = _PP_INCLUDE.match(source, token.start())
            if match is None:
                raise ValueError(f"Expected a literal RDL include path in {resolved.name}")
            include = match.group(1) or match.group(2)
            if (PurePosixPath(include).is_absolute() or PureWindowsPath(include).drive
                or any(char in include for char in '\\"<>') or any(ord(c) < 32 for c in include)):
                raise ValueError(f"Invalid project-relative RDL include in {resolved.name}: {include!r}")
            visit(resolved.parent / include)
        active.remove(resolved)
        seen.add(resolved)

    for path in paths:
        visit(path)
    return sorted(seen)
