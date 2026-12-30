"""Verified factory and repo session-scope classification for hq_engine/brain.py (#311).

Ownership is verified from Git identity, configured factory/repo metadata, and optional trusted host
metadata, never from prose or a working directory path alone. Mixed, conflicting, reused-path, or
unattributed sessions fail closed with content-free skip reasons.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import urllib.parse

import yaml

try:
    from . import identity, settings
except ImportError:  # brain.py run as a script put this folder on sys.path
    import identity
    import settings

SCOPE_VERSION = 1

# Matches github.com remotes in HTTPS, SSH, git://, or scp form.
GITHUB_REMOTE_RE = re.compile(
    r'^(?:(?:https?|ssh|git)://(?:[^@/]+@)?github\.com(?::\d+)?/|(?:[^@/:]+@)?github\.com:)'
    r'([\w.-]+/[\w.-]+?)(?:\.git)?/?$',
    re.IGNORECASE,
)
REPO_SLUG_RE = re.compile(r'^[\w.-]+/[\w.-]+$')
SCP_REMOTE_RE = re.compile(r'^(?:[^@/:]+@)?([^/:]+):(.+)$')
WORKTREE_RUN_DIR_RE = re.compile(r'/worktrees/[^/]+/[^/]+/(\d+)(?:/|$)')

# Structured keys inside tool calls / session metadata (normalized snake_case).
# Never includes prose, command strings, diffs, prompts, or outputs.
WORKSPACE_KEYS = frozenset({
    'cwd', 'cwds', 'workdir', 'working_dir', 'working_directory',
    'workspace', 'workspaces', 'workspace_root', 'workspace_path',
    'workspace_uri', 'workspace_uris',
    'worktree', 'worktree_path', 'repo_path', 'repo_root',
    'project_root', 'project_path',
})

FILE_PATH_KEYS = frozenset({
    'path', 'paths', 'file', 'files', 'file_path', 'file_paths',
    'filepath', 'filepaths', 'filename', 'file_name',
    'target_file', 'target_path', 'source_file', 'source_path',
    'dest_file', 'dest_path', 'destination', 'src', 'dest',
    'directory', 'dir', 'directory_path', 'search_path',
    'root', 'root_dir', 'absolute_path', 'uri', 'uris', 'notebook_path',
})

SKIP_VALUE_KEYS = frozenset({
    'text', 'content', 'contents', 'output', 'stdout', 'stderr',
    'diff', 'patch', 'command', 'cmd', 'command_line', 'script', 'code',
    'prompt', 'message', 'body', 'title', 'summary', 'description',
    'old_string', 'new_string', 'replacement', 'target', 'query', 'pattern',
    'patterns', 'results', 'reason', 'note', 'notes', 'answer', 'question',
})


def norm_key(key: object) -> str:
    text = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', str(key))
    return text.lower().replace('-', '_')


def decode_local_path(value: object) -> str | None:
    """Decode a local path or file:// URI into a filesystem path string; ignore remote URLs and blanks."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if '://' in raw:
        parts = urllib.parse.urlsplit(raw)
        if parts.scheme.lower() != 'file':
            return None
        if parts.netloc and parts.netloc.lower() not in ('', 'localhost'):
            return None
        decoded = urllib.parse.unquote(parts.path)
        return decoded or None
    if raw.startswith(('http:', 'https:', 'mailto:', 'ssh:', 'git:')):
        return None
    return raw


def normalize_remote(url: object, base: Path | None = None) -> tuple[str | None, str | None]:
    """Normalize a git remote URL into (canonical_remote, github_slug_lower). Strips embedded credentials."""
    if not isinstance(url, str):
        return None, None
    raw = url.strip()
    if not raw:
        return None, None
    match = GITHUB_REMOTE_RE.match(raw)
    if match:
        slug = match.group(1).casefold()
        return f'github:{slug}', slug
    if '://' in raw:
        parts = urllib.parse.urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme == 'file':
            local = urllib.parse.unquote(parts.path)
            if local:
                try:
                    resolved = str(Path(local).resolve())
                except OSError:
                    resolved = local
                return f'local:{resolved.rstrip("/")}', None
            return None, None
        host = (parts.hostname or '').lower()
        port = f':{parts.port}' if parts.port else ''
        path = re.sub(r'\.git$', '', parts.path.rstrip('/'))
        if host:
            return f'{scheme}://{host}{port}{path}', None
        return None, None
    scp = SCP_REMOTE_RE.match(raw)
    if scp and not raw.startswith('/'):
        host = scp.group(1).lower()
        path = re.sub(r'\.git$', '', scp.group(2).strip().lstrip('/').rstrip('/'))
        if host == 'github.com' and REPO_SLUG_RE.fullmatch(path):
            slug = path.casefold()
            return f'github:{slug}', slug
        return f'ssh://{host}/{path}', None
    # Local filesystem path remote (e.g. /tmp/repo.git or ../repo.git).
    try:
        p = Path(raw).expanduser()
        if not p.is_absolute() and base is not None:
            p = base / p
        resolved = str(p.resolve())
    except OSError:
        resolved = raw
    return f'local:{resolved.rstrip("/")}', None


@dataclass(frozen=True)
class GitIdentity:
    remote: str | None = None
    github: str | None = None
    roots: tuple[str, ...] = ()
    common_dir: str | None = None
    common_id: str | None = None
    toplevel: str | None = None

    def to_dict(self) -> dict:
        out: dict = {}
        if self.remote:
            out['remote'] = self.remote
        if self.github:
            out['github'] = self.github
        if self.roots:
            out['roots'] = list(self.roots)
        if self.common_dir:
            out['common_dir'] = self.common_dir
        if self.common_id:
            out['common_id'] = self.common_id
        if self.toplevel:
            out['toplevel'] = self.toplevel
        return out

    @classmethod
    def from_dict(cls, data: object) -> GitIdentity | None:
        if not isinstance(data, dict):
            return None
        remote = data.get('remote') if isinstance(data.get('remote'), str) and data.get('remote').strip() else None
        github = data.get('github') if isinstance(data.get('github'), str) and data.get('github').strip() else None
        if github:
            github = github.strip().casefold()
            if not remote:
                remote = f'github:{github}'
        raw_roots = data.get('roots') or ()
        if not isinstance(raw_roots, (list, tuple)) or any(not isinstance(r, str) or not r.strip() for r in raw_roots):
            return None
        roots = tuple(sorted({r.strip().lower() for r in raw_roots}))
        common_dir = data.get('common_dir') if isinstance(data.get('common_dir'), str) and data.get('common_dir').strip() else None
        common_id = data.get('common_id') if isinstance(data.get('common_id'), str) and data.get('common_id').strip() else None
        toplevel = data.get('toplevel') if isinstance(data.get('toplevel'), str) and data.get('toplevel').strip() else None
        if not any((remote, roots, common_dir, common_id)):
            return None
        return cls(remote=remote, github=github, roots=roots, common_dir=common_dir,
                   common_id=common_id, toplevel=toplevel)

    def has_portable_id(self) -> bool:
        return bool(self.remote or self.roots or self.common_id)


def same_git_repo(a: GitIdentity, b: GitIdentity) -> bool:
    """True when two GitIdentity values denote the same repository (including linked worktrees and moved clones)."""
    if a.remote and b.remote:
        if a.remote != b.remote:
            return False
        if a.roots and b.roots:
            return bool(set(a.roots) & set(b.roots))
        return True
    if a.roots and b.roots:
        if not (set(a.roots) & set(b.roots)):
            return False
        if a.remote or b.remote:
            # One has a remote and the other does not: accept only if they share the exact git common dir/inode.
            if a.common_id and b.common_id:
                return a.common_id == b.common_id
            return bool(a.common_dir and b.common_dir and a.common_dir == b.common_dir)
        return True
    if a.common_id and b.common_id:
        return a.common_id == b.common_id
    return bool(a.common_dir and b.common_dir and a.common_dir == b.common_dir)


def _path_is_within(path_str: str, base_str: str) -> bool:
    """Lexical path containment check after normpath, safe even when paths no longer exist."""
    try:
        p = os.path.normpath(path_str)
        b = os.path.normpath(base_str)
    except (TypeError, ValueError):
        return False
    return p == b or p.startswith(b.rstrip(os.sep) + os.sep)


class GitResolver:
    """Cached live Git identity resolver. Walks up to the nearest .git entry to avoid redundant git invocations."""

    def __init__(self) -> None:
        self._by_root: dict[Path, GitIdentity | None] = {}
        self._context_by_gitdir: dict[Path, dict | None] = {}

    def _enclosing_git_dir(self, directory: Path) -> Path | None:
        cur = directory
        for candidate in (cur, *cur.parents):
            if os.path.exists(candidate / '.git'):
                return candidate
        return None

    def git_identity(self, path: Path) -> GitIdentity | None:
        """Return live GitIdentity for an existing file or directory inside a git worktree, else None."""
        resolved = _real(path)
        if not os.path.exists(resolved):
            return None
        directory = resolved if os.path.isdir(resolved) else resolved.parent
        enclosing = self._enclosing_git_dir(directory)
        if enclosing is None:
            return None
        if enclosing in self._by_root:
            return self._by_root[enclosing]
        ident = self._probe_git(enclosing)
        self._by_root[enclosing] = ident
        return ident

    def _probe_git(self, directory: Path) -> GitIdentity | None:
        try:
            identity.check_files(directory)  # no pipe for git to wait on
            rev = subprocess.run(
                ['git', '-C', str(directory), 'rev-parse', '--show-toplevel', '--git-common-dir'],
                capture_output=True, text=True, timeout=10,
                # a damaged repo is no part of the one around it
                env={**os.environ, 'GIT_CEILING_DIRECTORIES': os.path.dirname(directory)},
            )
        except (OSError, subprocess.TimeoutExpired, settings.HqError):
            return None
        lines = rev.stdout.splitlines()
        if rev.returncode != 0 or len(lines) < 2:
            return None
        try:
            toplevel = Path(lines[0]).resolve()
            common = (directory / Path(lines[1])).resolve()
        except OSError:
            return None
        if not directory.is_relative_to(toplevel):
            return None

        common_id = None
        try:
            st = common.stat()
            common_id = f'{st.st_dev}:{st.st_ino}'
        except OSError:
            pass

        remote, github = self._probe_remote(toplevel)
        roots = self._probe_roots(toplevel)
        return GitIdentity(
            remote=remote,
            github=github,
            roots=roots,
            common_dir=str(common),
            common_id=common_id,
            toplevel=str(toplevel),
        )

    def _probe_remote(self, toplevel: Path) -> tuple[str | None, str | None]:
        try:
            out = subprocess.run(
                ['git', '-C', str(toplevel), 'remote', '-v'],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None, None
        if out.returncode != 0:
            return None, None
        remotes: dict[str, str] = {}
        for line in out.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                remotes.setdefault(parts[0], parts[1])
        chosen = remotes.get('origin') or (next(iter(remotes.values())) if remotes else None)
        if not chosen:
            return None, None
        return normalize_remote(chosen, base=toplevel)

    def _probe_roots(self, toplevel: Path) -> tuple[str, ...]:
        for ref in ('HEAD', '--all'):
            try:
                out = subprocess.run(
                    ['git', '-C', str(toplevel), 'rev-list', '--max-parents=0', ref],
                    capture_output=True, text=True, timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired):
                return ()
            if out.returncode == 0 and out.stdout.strip():
                return tuple(sorted({line.strip().lower() for line in out.stdout.splitlines() if line.strip()}))
        return ()

    def hq_context_for_path(self, path: Path) -> dict | None:
        """Read trusted <git-dir>/jflow/<N>/hq-context.json for a live conduct/web worktree, if present."""
        resolved = _real(path)
        if not os.path.exists(resolved):
            return None
        directory = resolved if os.path.isdir(resolved) else resolved.parent
        try:
            out = subprocess.run(
                ['git', '-C', str(directory), 'rev-parse', '--git-dir', '--abbrev-ref', 'HEAD'],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = out.stdout.splitlines()
        if out.returncode != 0 or not lines:
            return None
        try:
            git_dir = (directory / Path(lines[0])).resolve()
        except OSError:
            return None
        if git_dir in self._context_by_gitdir:
            return self._context_by_gitdir[git_dir]
        branch = lines[1].strip() if len(lines) > 1 else ''
        numbers: list[str] = []
        m = re.fullmatch(r'jflow/(\d+)', branch)
        if m:
            numbers.append(m.group(1))
        wt_m = WORKTREE_RUN_DIR_RE.search(str(directory))
        if wt_m and wt_m.group(1) not in numbers:
            numbers.append(wt_m.group(1))
        ctx = None
        for num in numbers:
            candidate = git_dir / 'jflow' / num / 'hq-context.json'
            if candidate.is_file() and not candidate.is_symlink():
                try:
                    data = json.loads(candidate.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    data = None
                if isinstance(data, dict):
                    ctx = data
                    break
        self._context_by_gitdir[git_dir] = ctx
        return ctx


@dataclass(frozen=True)
class OwnerRecord:
    factory: str | None
    repo: str | None
    owner_kind: str  # 'factory_brain', 'factory_repo', 'repo', 'standalone'
    project_name: str
    checkout: Path
    git: GitIdentity


@dataclass(frozen=True)
class ScopeResult:
    ok: bool
    reason: str | None = None
    git: GitIdentity | None = None
    factory: str | None = None
    repo: str | None = None
    owner_kind: str | None = None
    toplevels: tuple[str, ...] = ()
    host_metadata: bool = False

    def to_header_scope(self) -> dict:
        out: dict = {'version': SCOPE_VERSION}
        if self.git is not None:
            out['git'] = self.git.to_dict()
        if self.toplevels:
            out['toplevels'] = list(self.toplevels)
        if self.factory:
            out['factory'] = self.factory
        if self.repo:
            out['repo'] = self.repo
        if self.owner_kind:
            out['owner_kind'] = self.owner_kind
        if self.host_metadata:
            out['host_metadata'] = True
        return out


_real = settings.resolved


def _factory_settings(root: Path) -> dict | None:
    """A factory's hq.yml, None when it is missing or cannot be used: the sessions it would claim stay unattributed. hq
    names the fault before it starts a brain; here one factory's broken file must not stop another factory's."""
    try:
        return settings.load_instance(root) if settings.present(root / 'hq.yml') else None
    except settings.Unreadable:
        return None


def _read_yaml_dict(path: Path) -> dict | None:
    """The map in a brain's .hq/projects.yml, None for a missing or broken one."""
    if not os.path.isfile(path):
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, ArithmeticError, AttributeError, LookupError, RecursionError, TypeError, yaml.YAMLError):
        return None  # ValueError: a date YAML cannot build, such as 2026-02-31
    return data if isinstance(data, dict) else None


def _main_checkout(path: Path) -> Path:
    path = _real(path)
    if os.path.isfile(path / '.git'):
        try:
            out = subprocess.run(
                ['git', '-C', str(path), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                capture_output=True, text=True, timeout=10,
            )
            common = out.stdout.strip()
            main = Path(common).parent.resolve() if out.returncode == 0 and common else None
            if main and main != path and (main / '.git').is_dir():
                return main
        except (OSError, subprocess.TimeoutExpired):
            pass
    return path


def _resolve_connected_checkout(factory_root: Path, repo_nwo: str, resolver: GitResolver) -> Path | None:
    """Resolve a factory's connected repo checkout via .hq/repos.yml or sibling git origin, verifying origin."""
    bases = list(dict.fromkeys([_real(factory_root), _main_checkout(factory_root)]))
    try:
        maps = [(base, settings.checkout_map(base / '.hq' / 'repos.yml')) for base in bases]
    except settings.HqError:
        return None  # it may map the repo, so a sibling with the same origin is no answer
    for base, data in maps:
        for key, value in data.items():
            if key.casefold() == repo_nwo.casefold():
                candidate = _real(base / settings.expand(value, key))
                if not os.path.isdir(candidate):
                    return None
                gid = resolver.git_identity(candidate)
                if gid is None:
                    return None
                if gid.github is not None and gid.github != repo_nwo.casefold():
                    return None
                return candidate
    for base in bases:
        parent = base.parent
        if not parent.is_dir():
            continue
        try:
            siblings = sorted(parent.iterdir())
        except OSError:
            continue
        for sibling in siblings:
            if not os.path.exists(sibling / '.git'):
                continue
            gid = resolver.git_identity(sibling)
            if gid and gid.github == repo_nwo.casefold():
                return sibling.resolve()
    return None


def load_optional_host_metadata() -> dict[str, dict]:
    """Load optional owner-only host session metadata JSON, if configured and safe.

    Supported formats:
      {"<harness>/<session_id>": {"factory": "...", "repo": "...", "git_remote": "..."}}
    or
      {"sessions": {"<harness>/<session_id>": {...}}}
    Fails closed (returns {}) if the file is missing, a symlink, world/group accessible, or malformed.
    """
    explicit = os.environ.get('HQ_BRAIN_HOST_METADATA')
    if explicit:
        path = Path(explicit).expanduser()
    else:
        state_home = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state')
        path = state_home / 'hq' / 'session-metadata.json'
    if not path.exists() and not path.is_symlink():
        return {}
    try:
        st = os.lstat(path)
    except OSError:
        return {}
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return {}
    if hasattr(os, 'getuid') and st.st_uid != os.getuid():
        return {}
    if stat.S_IMODE(st.st_mode) & 0o077:
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    mapping = data.get('sessions') if isinstance(data.get('sessions'), dict) else data
    return {str(k): v for k, v in mapping.items() if isinstance(v, dict)}


class ScopeRegistry:
    """Known configured factories, brains, and connected repos with their live verified Git identities."""

    def __init__(self, resolver: GitResolver | None = None) -> None:
        self.resolver = resolver or GitResolver()
        self.owners: list[OwnerRecord] = []
        self.host_metadata: dict[str, dict] = load_optional_host_metadata()
        self._seen_keys: set[tuple[str | None, str | None, str, str]] = set()

    def _add_owner(self, factory: str | None, repo: str | None, owner_kind: str,
                   project_name: str, checkout: Path) -> None:
        try:
            resolved = checkout.resolve()
        except OSError:
            return
        gid = self.resolver.git_identity(resolved)
        if gid is None:
            return
        key = (factory, repo, owner_kind, gid.toplevel or str(resolved))
        if key in self._seen_keys:
            return
        self._seen_keys.add(key)
        self.owners.append(OwnerRecord(
            factory=factory,
            repo=repo,
            owner_kind=owner_kind,
            project_name=project_name,
            checkout=resolved,
            git=gid,
        ))

    def register_factory(self, factory_root: Path, factory_nwo: str | None = None) -> str | None:
        """Register a factory checkout, its brain (subfolder or submodule), and all its connected repos."""
        factory_root = _real(factory_root)
        cfg = _factory_settings(factory_root)
        if cfg is None:
            return None
        fac_git = self.resolver.git_identity(factory_root)
        if fac_git is None:
            return None
        if factory_nwo and fac_git.github and fac_git.github != factory_nwo.casefold():
            # Refused: factories.yml path points at a checkout with a mismatched origin (path reuse).
            return None
        existing_fac = next((o.factory for o in self.owners_for_git(fac_git) if o.factory and o.owner_kind == 'factory_repo'), None)
        fac_key = (
            existing_fac
            or fac_git.github
            or (factory_nwo.casefold() if factory_nwo else None)
            or str(cfg.get('name') or factory_root.name).casefold()
        )
        fac_name = str(cfg.get('name') or factory_root.name)
        self._add_owner(fac_key, fac_git.github, 'factory_repo', fac_name, factory_root)

        brain_rel = cfg.get('brain')
        if isinstance(brain_rel, str) and brain_rel.strip():
            brain_path = _real(factory_root / settings.expand(brain_rel, 'brain'))
            if os.path.isdir(brain_path):
                brain_git = self.resolver.git_identity(brain_path)
                if brain_git is not None:
                    self._add_owner(fac_key, brain_git.github, 'factory_brain', 'hq-brain', brain_path)

        repos = cfg.get('repos')
        if isinstance(repos, list):
            used_names = {'hq-brain'}
            for entry in repos:
                if not isinstance(entry, str) or not REPO_SLUG_RE.fullmatch(entry):
                    continue
                checkout = _resolve_connected_checkout(factory_root, entry, self.resolver)
                if checkout is None:
                    continue
                short = entry.split('/')[1]
                pname = short if short not in used_names else entry
                used_names.add(pname)
                self._add_owner(fac_key, entry.casefold(), 'repo', pname, checkout)
        return fac_key

    def register_host_org(self) -> None:
        """Load every factory listed in the host HQ's org.yml (via $HQ_ORG or ~/.config/hq/factories.yml)."""
        try:
            host = settings.read_host()
            pinned = os.environ.get('HQ_ORG')
            if not (pinned or host.get('hq')):
                return
            hq_dir = _real(settings.expand(pinned, '$HQ_ORG')) if pinned else settings.host_path(host['hq'])
        except settings.HqError:
            return  # the HQ, or a path it needs, is not known
        org, errors = settings.read_org(hq_dir)
        if errors:
            return
        paths_map = host.get('paths') or {}
        for fac_nwo in org['factories']:
            fac_path = None
            mapped = next((v for k, v in paths_map.items() if k.casefold() == fac_nwo.casefold()), None)
            if mapped:
                candidate = settings.host_path(mapped)
                fac_path = candidate if os.path.isdir(candidate) else None
            elif os.path.isdir(hq_dir.parent):
                try:
                    siblings = sorted(hq_dir.parent.iterdir(),
                                      key=lambda p: (not os.path.isdir(p / '.git'), p.name))
                except OSError:
                    siblings = []
                for sibling in siblings:
                    if not os.path.exists(sibling / '.git'):
                        continue
                    gid = self.resolver.git_identity(sibling)
                    if gid and gid.github == fac_nwo.casefold():
                        fac_path = sibling.resolve()
                        break
            if fac_path is not None:
                self.register_factory(fac_path, factory_nwo=fac_nwo)

    def register_root_and_projects(self, root: Path | None, projects: dict[str, Path] | None = None,
                                   *, explicit_root: bool = True, aliases: list[Path] | tuple[Path, ...] = ()) -> str | None:
        """Register an explicit --root (factory, factory brain, or repo brain) plus any --project entries.
        Returns the root's factory key when root belongs to a factory, else None."""
        root_factory = None
        if root is not None and explicit_root:
            resolved = root.resolve()
            factory = next((p for p in (resolved, resolved.parent) if os.path.lexists(p / 'hq.yml')), None)
            if factory and _factory_settings(factory) is None:
                return None  # a factory whose hq.yml cannot be used owns nothing, and neither does what it was given
            if (resolved / 'hq.yml').is_file():
                root_factory = self.register_factory(resolved)
            elif (resolved.parent / 'hq.yml').is_file():
                root_factory = self.register_factory(resolved.parent)
                # Also register the brain itself if it is a separate submodule or checkout.
                brain_git = self.resolver.git_identity(resolved)
                if brain_git is not None:
                    self._add_owner(root_factory, brain_git.github, 'factory_brain', 'hq-brain', resolved)
            else:
                gid = self.resolver.git_identity(resolved)
                if gid is not None:
                    # Check if this root is a connected repo already registered under a single host factory.
                    existing = self.owners_for_git(gid)
                    if existing:
                        facs = {o.factory for o in existing if o.factory}
                        if len(facs) == 1:
                            root_factory = next(iter(facs))
                    else:
                        self._add_owner(None, gid.github, 'standalone', 'hq-brain', resolved)
            # Load .hq/projects.yml under root if present.
            proj_cfg = _read_yaml_dict(resolved / '.hq' / 'projects.yml')
            if proj_cfg and isinstance(proj_cfg.get('projects'), dict):
                for name, raw_p in proj_cfg['projects'].items():
                    if isinstance(raw_p, str) and raw_p.strip():
                        p = (resolved / Path(raw_p).expanduser()).resolve()
                        gid = self.resolver.git_identity(p)
                        if gid is not None and not self.owners_for_git(gid):
                            self._add_owner(root_factory, gid.github, 'repo' if root_factory else 'standalone',
                                            str(name), p)
        for alias in aliases:
            gid = self.resolver.git_identity(alias)
            if gid is not None:
                self._add_owner(root_factory, gid.github, 'factory_brain', 'hq-brain', alias)
        for name, path in (projects or {}).items():
            gid = self.resolver.git_identity(path)
            if gid is None:
                continue
            if not self.owners_for_git(gid):
                self._add_owner(root_factory, gid.github, 'repo' if root_factory else 'standalone', str(name), path)
        return root_factory

    def owners_for_git(self, gid: GitIdentity) -> list[OwnerRecord]:
        return [owner for owner in self.owners if same_git_repo(owner.git, gid)]

    def owner_for_path_lexical(self, path_str: str) -> OwnerRecord | None:
        """Return an OwnerRecord whose configured checkout lexically encloses path_str, deepest first."""
        best = None
        for owner in sorted(self.owners, key=lambda o: -len(o.checkout.parts)):
            if _path_is_within(path_str, str(owner.checkout)):
                best = owner
                break
        return best

    def factory_for_git(self, gid: GitIdentity) -> set[str]:
        return {o.factory for o in self.owners_for_git(gid) if o.factory}

    def resolve_project_scope(self, value: str, root: Path | None = None,
                              allowed_gids: list[GitIdentity] | None = None) -> tuple[list[GitIdentity], str | None]:
        """Resolve `sessions search --project NAME_OR_PATH` into (verified GitIdentities, optional factory filter)."""
        raw = value.strip()
        if not raw:
            return [], None
        matches: list[GitIdentity] = []
        matched_factories: set[str] = set()
        # 1. Explicit path: verify via live Git identity ONLY (never string-match a non-git or missing path).
        candidate = Path(raw).expanduser()
        if candidate.exists():
            gid = self.resolver.git_identity(candidate)
            if gid is not None:
                matches.append(gid)
                owners = self.owners_for_git(gid)
                facs = {o.factory for o in owners if o.factory}
                if len(facs) == 1:
                    matched_factories |= facs
        # 2. Match by configured repo nwo, short project name, or factory name/key.
        low = raw.casefold()
        for owner in self.owners:
            name_hit = (
                owner.project_name.casefold() == low
                or (owner.repo and owner.repo.casefold() == low)
                or (owner.repo and owner.repo.split('/')[-1].casefold() == low)
                or (owner.factory and owner.factory.casefold() == low)
                or owner.checkout.name.casefold() == low
            )
            if name_hit:
                if owner.factory:
                    matched_factories.add(owner.factory)
                if not any(same_git_repo(owner.git, m) for m in matches):
                    matches.append(owner.git)
        if allowed_gids is not None:
            matches = [m for m in matches if any(same_git_repo(m, a) for a in allowed_gids)]
        target_factory = next(iter(matched_factories)) if len(matched_factories) == 1 else None
        return matches, target_factory

    def resolve_project_target(self, value: str, root: Path | None = None,
                               allowed_gids: list[GitIdentity] | None = None) -> list[GitIdentity]:
        """Resolve a `sessions search --project NAME_OR_PATH` value into verified GitIdentity target(s)."""
        return self.resolve_project_scope(value, root=root, allowed_gids=allowed_gids)[0]


def _extract_structured_paths(obj: object, ws_out: list[str], file_out: list[str]) -> None:
    """Recursively extract structured workspace and file paths from a tool_call input, ignoring prose keys."""
    if isinstance(obj, str):
        text = obj.strip()
        if text.startswith('{') and text.endswith('}'):
            try:
                parsed = json.loads(text)
            except ValueError:
                return
            if isinstance(parsed, dict):
                _extract_structured_paths(parsed, ws_out, file_out)
        return
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                _extract_structured_paths(item, ws_out, file_out)
        return
    if not isinstance(obj, dict):
        return
    for key, val in obj.items():
        nk = norm_key(key)
        if nk in SKIP_VALUE_KEYS:
            continue
        if nk in WORKSPACE_KEYS:
            _collect_path_values(val, ws_out)
        elif nk in FILE_PATH_KEYS:
            _collect_path_values(val, file_out)
        elif isinstance(val, (dict, list)):
            _extract_structured_paths(val, ws_out, file_out)


def _collect_path_values(val: object, out: list[str]) -> None:
    if isinstance(val, str):
        decoded = decode_local_path(val)
        if decoded:
            out.append(decoded)
    elif isinstance(val, list):
        for item in val:
            if isinstance(item, str):
                decoded = decode_local_path(item)
                if decoded:
                    out.append(decoded)
            elif isinstance(item, dict):
                for sub_k in ('path', 'file', 'file_path', 'uri', 'cwd'):
                    decoded = decode_local_path(item.get(sub_k))
                    if decoded:
                        out.append(decoded)


def _dedupe_gids(gids: list[GitIdentity]) -> list[GitIdentity]:
    unique: list[GitIdentity] = []
    for gid in gids:
        if not any(same_git_repo(gid, existing) for existing in unique):
            unique.append(gid)
    return unique


def _nearest_existing_dir(path: Path) -> Path | None:
    try:
        if path.exists():
            resolved = path.resolve()
            return resolved if resolved.is_dir() else resolved.parent
        for parent in path.parents:
            if parent.exists():
                resolved = parent.resolve()
                return resolved if resolved.is_dir() else resolved.parent
    except OSError:
        return None
    return None


def _resolve_relative(raw: str, base_cwd: str | None) -> str | None:
    p = Path(raw).expanduser()
    if p.is_absolute():
        return os.path.normpath(str(p))
    if not base_cwd:
        return None
    base = Path(base_cwd).expanduser()
    if not base.is_absolute():
        return None
    return os.path.normpath(str(base / p))


def _collect_session_cwds(header: dict, events: list[dict]) -> tuple[list[str], bool]:
    """Return (ordered unique session-level working directories/workspaces, malformed_flag)."""
    cwds: list[str] = []
    malformed = bool(header.get('malformed_workspaces'))

    def add(value: object) -> None:
        decoded = decode_local_path(value)
        if decoded and decoded not in cwds:
            cwds.append(decoded)

    for key in ('cwd', 'worktree_path', 'worktreePath', 'workspace_root'):
        val = header.get(key)
        if val is not None:
            if isinstance(val, str):
                if val.strip():
                    add(val)
            else:
                malformed = True

    for key in ('cwds', 'workspaces', 'workspace_uris'):
        val = header.get(key)
        if val is not None:
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        decoded = decode_local_path(item)
                        if decoded is None:
                            malformed = True
                        elif decoded not in cwds:
                            cwds.append(decoded)
                    elif item not in (None, ''):
                        malformed = True
            else:
                malformed = True

    for ev in events:
        if isinstance(ev, dict) and ev.get('cwd'):
            add(ev.get('cwd'))

    return cwds, malformed


def _harness_git_remote(header: dict) -> str | None:
    raw = header.get('git_remote')
    if not raw and isinstance(header.get('git'), dict):
        raw = header['git'].get('repository_url') or header['git'].get('remote_url')
    if not raw:
        return None
    remote, _ = normalize_remote(raw)
    return remote


def _lookup_host_metadata(header: dict, registry: ScopeRegistry) -> dict | None:
    if not registry.host_metadata:
        return None
    harness = str(header.get('harness') or '').strip()
    sid = str(header.get('session_id') or '').strip()
    candidates = []
    if harness and sid:
        candidates.append(f'{harness}/{sid}')
    if sid:
        candidates.append(sid)
    for key in candidates:
        if key in registry.host_metadata:
            return registry.host_metadata[key]
    return None


def verify_session_scope(
    header: dict,
    events: list[dict],
    registry: ScopeRegistry,
    *,
    allow_exported_scope: bool = True,
) -> ScopeResult:
    """Verify a session's ownership strictly from structured metadata, Git identity, factory config,
    and optional trusted host metadata. Never uses prose or working directory string matching alone."""
    resolver = registry.resolver
    session_cwds, malformed = _collect_session_cwds(header, events)
    if malformed:
        return ScopeResult(ok=False, reason='conflicting_metadata')

    # Check recorded scope stamped at export time (enables moved checkouts and blocks path-reuse leaks).
    recorded_scope = header.get('scope') if allow_exported_scope and 'scope' in header else None
    recorded_git: GitIdentity | None = None
    recorded_toplevels: tuple[str, ...] = ()
    if recorded_scope is not None:
        if not isinstance(recorded_scope, dict) or recorded_scope.get('version') != SCOPE_VERSION:
            return ScopeResult(ok=False, reason='invalid_scope')
        recorded_git = GitIdentity.from_dict(recorded_scope.get('git'))
        if recorded_git is None:
            return ScopeResult(ok=False, reason='invalid_scope')
        raw_tops = recorded_scope.get('toplevels')
        if raw_tops is not None:
            if not isinstance(raw_tops, list) or any(not isinstance(t, str) or not t.strip() for t in raw_tops):
                return ScopeResult(ok=False, reason='invalid_scope')
            recorded_toplevels = tuple(dict.fromkeys(os.path.normpath(t) for t in raw_tops))
        elif recorded_git.toplevel:
            recorded_toplevels = (os.path.normpath(recorded_git.toplevel),)

    found_gids: list[GitIdentity] = []
    seen_toplevels: list[str] = []
    live_paths_for_ctx: list[Path] = []

    if recorded_git is not None:
        # Recorded scope must carry a portable Git identity if its recorded path moved/reused.
        found_gids.append(recorded_git)
        for top in recorded_toplevels:
            if top not in seen_toplevels:
                seen_toplevels.append(top)
        # Validate every session-level cwd against recorded_git / recorded_toplevels.
        for raw_cwd in session_cwds:
            norm_cwd = os.path.normpath(str(Path(raw_cwd).expanduser()))
            inside_recorded = any(_path_is_within(norm_cwd, top) for top in recorded_toplevels)
            live_path = Path(raw_cwd).expanduser()
            if live_path.exists():
                live_gid = resolver.git_identity(live_path)
                if live_gid is not None and same_git_repo(live_gid, recorded_git):
                    live_paths_for_ctx.append(live_path)
                    if live_gid.toplevel and live_gid.toplevel not in seen_toplevels:
                        seen_toplevels.append(live_gid.toplevel)
                elif inside_recorded:
                    # The old path was reused by another repo (or replaced): valid ONLY if recorded_git has portable ID.
                    if not recorded_git.has_portable_id():
                        return ScopeResult(ok=False, reason='reused_path')
                elif live_gid is not None:
                    found_gids.append(live_gid)
                else:
                    return ScopeResult(ok=False, reason='not_a_git_repo')
            elif inside_recorded:
                if not recorded_git.has_portable_id():
                    return ScopeResult(ok=False, reason='missing_path')
            else:
                return ScopeResult(ok=False, reason='missing_path')
    else:
        if not session_cwds:
            return ScopeResult(ok=False, reason='missing_cwd')
        for raw_cwd in session_cwds:
            p = Path(raw_cwd).expanduser()
            if not p.exists():
                return ScopeResult(ok=False, reason='missing_path')
            gid = resolver.git_identity(p)
            if gid is None:
                return ScopeResult(ok=False, reason='not_a_git_repo')
            found_gids.append(gid)
            live_paths_for_ctx.append(p)
            if gid.toplevel and gid.toplevel not in seen_toplevels:
                seen_toplevels.append(gid.toplevel)

    # Check harness-reported git remote (e.g. Codex session_meta.git.repository_url).
    h_remote = _harness_git_remote(header)
    if h_remote and found_gids:
        primary = found_gids[0]
        if primary.remote and primary.remote != h_remote:
            return ScopeResult(ok=False, reason='conflicting_metadata')
        if not primary.remote:
            # If the harness remote matches a different known owner, treat as conflict.
            for owner in registry.owners:
                if owner.git.remote == h_remote and not same_git_repo(owner.git, primary):
                    return ScopeResult(ok=False, reason='conflicting_metadata')

    # Inspect structured paths inside tool_call events ONLY (never prose or command strings).
    base_cwd = session_cwds[0] if session_cwds else (recorded_git.toplevel if recorded_git else None)
    # Precompute whether each recorded toplevel still holds recorded_git on disk.
    recorded_top_still_same: dict[str, bool] = {}
    if recorded_git is not None:
        for top in recorded_toplevels:
            tp = Path(top)
            if tp.exists():
                live_top_gid = resolver.git_identity(tp)
                recorded_top_still_same[top] = live_top_gid is not None and same_git_repo(live_top_gid, recorded_git)
            else:
                recorded_top_still_same[top] = False

    for ev in events:
        if not isinstance(ev, dict) or ev.get('type') != 'tool_call':
            continue
        ws_paths: list[str] = []
        file_paths: list[str] = []
        _extract_structured_paths(ev.get('input'), ws_paths, file_paths)
        call_base = base_cwd
        if ws_paths:
            resolved_ws = _resolve_relative(ws_paths[0], base_cwd)
            if resolved_ws:
                call_base = resolved_ws
        for raw_p in (*ws_paths, *file_paths):
            abs_p = _resolve_relative(raw_p, call_base)
            if not abs_p:
                continue
            # If recorded_scope exists and abs_p sits inside a recorded toplevel that has since moved/been reused,
            # trust the export-time containment instead of whatever new repo was later placed at that path.
            if recorded_git is not None:
                matched_top = next((t for t in recorded_toplevels if _path_is_within(abs_p, t)), None)
                if matched_top is not None and not recorded_top_still_same.get(matched_top, False):
                    continue
            anc = _nearest_existing_dir(Path(abs_p))
            if anc is not None:
                gid = resolver.git_identity(anc)
                if gid is not None:
                    found_gids.append(gid)
                    if gid.toplevel and gid.toplevel not in seen_toplevels:
                        seen_toplevels.append(gid.toplevel)
                    continue
            # Even if the file path does not exist, check if it lexically targets another configured checkout
            # (only when not covered by a moved/reused recorded_toplevel above).
            lex_owner = registry.owner_for_path_lexical(abs_p)
            if lex_owner is not None:
                found_gids.append(lex_owner.git)

    unique_gids = _dedupe_gids(found_gids)
    if not unique_gids:
        return ScopeResult(ok=False, reason='unattributed')
    if len(unique_gids) > 1:
        factories_touched: set[str] = set()
        for gid in unique_gids:
            factories_touched |= registry.factory_for_git(gid)
        reason = 'mixed_factories' if len(factories_touched) > 1 else 'mixed_repos'
        return ScopeResult(ok=False, reason=reason)

    gid = unique_gids[0]
    matches = registry.owners_for_git(gid)

    # Gather optional trusted host metadata: <git-dir>/jflow/<N>/hq-context.json + optional host metadata file.
    live_meta_factory: str | None = None
    live_meta_repo: str | None = None
    meta_remote: str | None = None
    used_host_meta = False

    for lp in live_paths_for_ctx:
        ctx = resolver.hq_context_for_path(lp)
        if ctx:
            cf = ctx.get('factory')
            if isinstance(cf, str) and cf.strip():
                cf_low = cf.strip().casefold()
                if live_meta_factory and live_meta_factory != cf_low:
                    return ScopeResult(ok=False, reason='conflicting_metadata')
                live_meta_factory = cf_low
                used_host_meta = True

    hmeta = _lookup_host_metadata(header, registry)
    if hmeta:
        used_host_meta = True
        if isinstance(hmeta.get('factory'), str) and hmeta['factory'].strip():
            hf = hmeta['factory'].strip().casefold()
            if live_meta_factory and live_meta_factory != hf:
                return ScopeResult(ok=False, reason='conflicting_metadata')
            live_meta_factory = hf
        if isinstance(hmeta.get('repo'), str) and hmeta['repo'].strip():
            live_meta_repo = hmeta['repo'].strip().casefold()
        if isinstance(hmeta.get('git_remote'), str) and hmeta['git_remote'].strip():
            meta_remote, _ = normalize_remote(hmeta['git_remote'])

    # Cross-check recorded_scope factory/repo against live host metadata; stale recorded scope never overrides ambiguity.
    recorded_factory: str | None = None
    recorded_repo: str | None = None
    if recorded_scope is not None:
        rf = recorded_scope.get('factory')
        rr = recorded_scope.get('repo')
        if isinstance(rf, str) and rf.strip():
            recorded_factory = rf.strip().casefold()
            if live_meta_factory and live_meta_factory != recorded_factory:
                return ScopeResult(ok=False, reason='conflicting_metadata')
        if isinstance(rr, str) and rr.strip():
            recorded_repo = rr.strip().casefold()
            if live_meta_repo and live_meta_repo != recorded_repo:
                return ScopeResult(ok=False, reason='conflicting_metadata')

    if meta_remote and gid.remote and meta_remote != gid.remote:
        return ScopeResult(ok=False, reason='conflicting_metadata')

    if not matches:
        return ScopeResult(ok=False, reason='unknown_owner')

    if live_meta_repo:
        narrowed = [m for m in matches if m.repo and m.repo.casefold() == live_meta_repo]
        if not narrowed:
            return ScopeResult(ok=False, reason='conflicting_metadata')
        matches = narrowed

    if live_meta_factory:
        narrowed = [m for m in matches if m.factory and m.factory.casefold() == live_meta_factory]
        if not narrowed:
            return ScopeResult(ok=False, reason='conflicting_metadata')
        matches = narrowed

    distinct_factories = {m.factory for m in matches if m.factory}
    if len(distinct_factories) > 1:
        return ScopeResult(ok=False, reason='ambiguous_owner')

    if recorded_repo:
        narrowed = [m for m in matches if m.repo and m.repo.casefold() == recorded_repo]
        if not narrowed:
            return ScopeResult(ok=False, reason='conflicting_metadata')
        matches = narrowed

    if recorded_factory:
        narrowed = [m for m in matches if m.factory and m.factory.casefold() == recorded_factory]
        if not narrowed:
            return ScopeResult(ok=False, reason='conflicting_metadata')
        matches = narrowed

    # Prefer repo / factory_brain / factory_repo over standalone when choosing canonical record.
    priority = {'repo': 0, 'factory_brain': 1, 'factory_repo': 2, 'standalone': 3}
    chosen = min(matches, key=lambda m: priority.get(m.owner_kind, 9))
    return ScopeResult(
        ok=True,
        git=gid,
        factory=chosen.factory,
        repo=chosen.repo,
        owner_kind=chosen.owner_kind,
        toplevels=tuple(seen_toplevels),
        host_metadata=used_host_meta,
    )
