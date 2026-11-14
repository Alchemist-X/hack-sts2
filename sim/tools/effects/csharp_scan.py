"""Light-weight C# reader for the sim's content definitions (sim/Sts2Sim.Core/<Kind>/Defs/*.cs).

Not a C# parser: it relies on the regular shape of the ported defs (one sealed class per item, `const` ids, a
`CanonicalVars` array, overridden hooks that issue `XxxCmd.Method(...)` commands). Everything here is standard
library only and deterministic.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------------------------------------ source helpers


def strip_comments(src: str) -> str:
    """Remove // and /* */ comments, keep string literals (and their length-agnostic content) intact."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == '"' or (c == '@' and i + 1 < n and src[i + 1] == '"') or (c == '$' and i + 1 < n and src[i + 1] == '"'):
            j = i + (2 if c in '@$' else 1)
            verbatim = c == '@'
            while j < n:
                if src[j] == '\\' and not verbatim:
                    j += 2
                    continue
                if src[j] == '"':
                    if verbatim and j + 1 < n and src[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            out.append(src[i:j + 1])
            i = j + 1
        elif c == "'":
            j = i + 1
            while j < n and src[j] != "'":
                j += 2 if src[j] == '\\' else 1
            out.append(src[i:j + 1])
            i = j + 1
        elif src.startswith('//', i):
            j = src.find('\n', i)
            i = n if j < 0 else j
        elif src.startswith('/*', i):
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def match_close(src: str, open_idx: int, open_ch: str = '{', close_ch: str = '}') -> int:
    """Index of the bracket closing the one at open_idx (string literals skipped); -1 if unbalanced."""
    depth = 0
    i, n = open_idx, len(src)
    while i < n:
        c = src[i]
        if c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == '\\' else 1
            i = j + 1
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def split_args(argstr: str) -> list[str]:
    """Split a call's argument text on top-level commas."""
    args, depth, cur, i = [], 0, [], 0
    while i < len(argstr):
        c = argstr[i]
        if c == '"':
            j = i + 1
            while j < len(argstr) and argstr[j] != '"':
                j += 2 if argstr[j] == '\\' else 1
            cur.append(argstr[i:j + 1])
            i = j + 1
            continue
        if c in '([{<' and not (c == '<' and _is_less_than(argstr, i)):
            depth += 1
        elif c in ')]}>' and not (c == '>' and _is_greater_than(argstr, i)):
            depth -= 1
        if c == ',' and depth == 0:
            args.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if ''.join(cur).strip():
        args.append(''.join(cur).strip())
    return args


def _is_less_than(s: str, i: int) -> bool:
    # generic brackets follow an identifier directly (Apply<WeakPower>); comparisons have spaces around them
    return i == 0 or s[i - 1] == ' ' or (i + 1 < len(s) and s[i + 1] in ' =')


def _is_greater_than(s: str, i: int) -> bool:
    return (i > 0 and s[i - 1] in ' =-') or (i + 1 < len(s) and s[i + 1] == '=')


# ------------------------------------------------------------------------------------------------ model

# Game version the tables are generated for (set by CodeBase(core, version)); None = the pre-gating behaviour (every
# [VersionExclusive] class other than 0.111.0 excluded, no frozen-copy selection, version ternaries left as written).
TARGET_VERSION: str | None = None
V0113 = (0, 113, 0)


def version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in v.lstrip('vV').split('.'))


_VT_ATOM = r'(-?[\w.]+)'
_VT_COND = r'(?:GameVersions\.CurrentIsV0113|\b\w+\??\.IsV0113(?:\s*\?\?\s*GameVersions\.CurrentIsV0113)?)'
VERSION_TERNARY_RE = re.compile(r'(?:\(\s*' + _VT_COND + r'\s*\)|' + _VT_COND + r')\s*\?\s*' + _VT_ATOM
                                + r'\s*:\s*' + _VT_ATOM)


def resolve_version_ternaries(src: str) -> str:
    """`GameVersions.CurrentIsV0113 ? A : B` / `cs.IsV0113 ? A : B` with atom branches -> the branch of TARGET_VERSION
    (the env/v0113-gates inline gates: PhantomBlades, Speedster, Salvo, MinionDiveBomb, BrilliantScarf, ...)."""
    if TARGET_VERSION is None:
        return src
    pick = 1 if version_tuple(TARGET_VERSION) >= V0113 else 2
    return VERSION_TERNARY_RE.sub(lambda m: m.group(pick), src)


NUM_RE = re.compile(r'^-?\d+(\.\d+)?[mMfFdDLu]?$')


@dataclass
class Method:
    name: str
    params: str
    body: str
    is_override: bool


@dataclass
class ClassDef:
    name: str
    bases: list[str]
    is_abstract: bool
    path: str
    text: str                      # class body (comments stripped)
    consts: dict = field(default_factory=dict)
    methods: dict = field(default_factory=dict)   # name -> [Method]
    props: dict = field(default_factory=dict)     # expression-bodied property name -> expression text
    kind_root: str = ''            # CardDef / RelicModel / PotionModel / PowerModel
    id: str = ''


CLASS_RE = re.compile(r'\b(public|internal)\s+((?:sealed|abstract|static|partial)\s+)*class\s+(\w+)(?:<[^>]*>)?\s*(?::\s*([^{]+?))?\s*\{',
                      re.S)
CONST_RE = re.compile(r'\bconst\s+(?:string|int|decimal|long|double|float|bool)\s+(\w+)\s*=\s*([^;]+);')
STATIC_RO_RE = re.compile(r'\bstatic\s+readonly\s+(?:string|int|decimal)\s+(\w+)\s*=\s*([^;]+);')
METHOD_RE = re.compile(r'\b(public|protected|private|internal)\s+((?:override|static|virtual|sealed|async|new)\s+)*'
                       r'([\w<>\[\],.? ]+?)\s+(\w+)\s*\(', re.S)
PROP_RE = re.compile(r'\b(?:public|protected|private|internal)\s+(?:override\s+|static\s+|virtual\s+)*[\w<>\[\],.? ]+?\s+(\w+)\s*=>\s*([^;]+);')


def parse_literal(expr: str, consts: dict, global_consts: dict | None = None):
    expr = expr.strip()
    if expr.startswith('"') and expr.endswith('"'):
        return expr[1:-1]
    e = expr.rstrip('mMfFdDLu') if NUM_RE.match(expr) else expr
    if NUM_RE.match(expr):
        try:
            v = float(e)
            return int(v) if v == int(v) else v
        except ValueError:
            return None
    if expr in consts:
        return consts[expr]
    if '.' in expr:
        tail = expr.split('.')[-1]
        if global_consts and expr in global_consts:
            return global_consts[expr]
        if global_consts and tail in global_consts.get('__bare__', {}):
            return global_consts['__bare__'][tail]
    m = re.match(r'^nameof\((\w+)\)$', expr)
    if m:
        return m.group(1)
    m = re.match(r'^\(int\)\s*(.+)$', expr)
    if m:
        return parse_literal(m.group(1), consts, global_consts)
    m = re.match(r'^(-?[\w.]+)\s*([*+\-/])\s*(-?[\w.]+)$', expr)
    if m:
        a = parse_literal(m.group(1), consts, global_consts)
        b = parse_literal(m.group(3), consts, global_consts)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            op = m.group(2)
            v = a * b if op == '*' else a + b if op == '+' else a - b if op == '-' else (a / b if b else None)
            if v is not None:
                return int(v) if v == int(v) else v
    return None


def scan_file(path: str) -> list[ClassDef]:
    with open(path, encoding='utf-8-sig') as f:
        src = resolve_version_ternaries(strip_comments(f.read()))
    out = []
    for m in CLASS_RE.finditer(src):
        mods = m.group(0)
        name = m.group(3)
        bases = [b.strip() for b in (m.group(4) or '').split(',') if b.strip()]
        bases = [re.sub(r'<.*', '', b) for b in bases]
        start = m.end() - 1
        end = match_close(src, start)
        if end < 0:
            continue
        body = src[start + 1:end]
        cd = ClassDef(name=name, bases=bases, is_abstract='abstract' in mods, path=path, text=body)
        # attributes immediately before the class
        pre = src[max(0, m.start() - 200):m.start()]
        if re.search(r'\[SimExclude\]\s*$', pre):
            cd.is_abstract = True  # excluded from registries; treated like abstract
        xm = re.search(r'\[VersionExclusive\("([^"]+)"\)', pre[-120:])
        if xm and (version_tuple(TARGET_VERSION) < version_tuple(xm.group(1)) if TARGET_VERSION
                   else xm.group(1) != '0.111.0'):
            cd.is_abstract = True  # content of a later game version than the tables: not in that version's game
        # frozen copy (env/v0113-gates, Registries.cs RulesUntilAttribute): replaces the current class for the versions
        # [From, Until]; never part of a later version's tables
        cd.rules_until = None
        rm = re.search(r'\[RulesUntil\((?:GameVersions\.V(\d)(\d{3})|"([^"]+)")\)(?:\s*\{\s*From\s*=\s*"([^"]+)"\s*\})?\]',
                       pre[-200:])
        if rm:
            until = rm.group(3) or f'{rm.group(1)}.{int(rm.group(2))}.0'
            cd.rules_until = (until, rm.group(4))
        cd.excluded_version = None
        vm = re.search(r'\[VersionExclusive\("([^"]+)"\)\]\s*$', pre)
        if vm:
            cd.excluded_version = vm.group(1)
        for cm in CONST_RE.finditer(body):
            v = parse_literal(cm.group(2), cd.consts)
            if v is not None:
                cd.consts[cm.group(1)] = v
        for cm in STATIC_RO_RE.finditer(body):
            v = parse_literal(cm.group(2), cd.consts)
            if v is not None:
                cd.consts.setdefault(cm.group(1), v)
        for pm in PROP_RE.finditer(body):
            cd.props.setdefault(pm.group(1), pm.group(2).strip())
        for mm in METHOD_RE.finditer(body):
            mname = mm.group(4)
            if mname in ('if', 'for', 'foreach', 'while', 'switch', 'return', 'new', 'using', 'catch'):
                continue
            popen = mm.end() - 1
            pclose = match_close(body, popen, '(', ')')
            if pclose < 0:
                continue
            rest = body[pclose + 1:pclose + 400]
            bm = re.match(r'\s*(?:where[^{]*)?(\{|=>)', rest)
            if not bm:
                continue
            if bm.group(1) == '{':
                bstart = pclose + 1 + bm.end() - 1
                bend = match_close(body, bstart)
                mbody = body[bstart + 1:bend] if bend > 0 else ''
            else:
                semi = body.find(';', pclose + 1 + bm.end())
                mbody = body[pclose + 1 + bm.end():semi]
            cd.methods.setdefault(mname, []).append(
                Method(mname, body[popen + 1:pclose], mbody, 'override' in (mm.group(2) or '')))
        out.append(cd)
    return out


ROOTS = ('CardDef', 'RelicModel', 'PotionModel', 'PowerModel')


class CodeBase:
    """All classes of a sim Core tree, with base-class resolution, global consts and registry-style ids."""

    def __init__(self, core_dir: str, version: str | None = None):
        global TARGET_VERSION
        TARGET_VERSION = version
        self.core_dir = core_dir
        self.version = version
        self.all: list[ClassDef] = []
        self.classes: dict[str, ClassDef] = {}   # name -> first class of that name that is a content model (else first)
        self.global_consts: dict = {'__bare__': {}}
        files = []
        for root, _dirs, names in os.walk(core_dir):
            for n in names:
                if n.endswith('.cs'):
                    files.append(os.path.join(root, n))
        files.sort()
        for p in files:
            self.all.extend(scan_file(p))
        for cd in self.all:
            self.classes.setdefault(cd.name, cd)
        for cd in self.all:
            for k, v in cd.consts.items():
                self.global_consts.setdefault(f'{cd.name}.{k}', v)
        # resolve consts that reference other classes' consts (e.g. DexterityPower.PowerId)
        for _ in range(2):
            for cd in self.all:
                for cm in CONST_RE.finditer(cd.text):
                    if cm.group(1) not in cd.consts:
                        v = parse_literal(cm.group(2), cd.consts, self.global_consts)
                        if v is not None:
                            cd.consts[cm.group(1)] = v
                            self.global_consts.setdefault(f'{cd.name}.{cm.group(1)}', v)
        for cd in self.all:
            cd.kind_root = self._root_of_class(cd)
        # name index prefers content-model classes (a relic and a monster may share a class name)
        for cd in self.all:
            if cd.kind_root and not self.classes[cd.name].kind_root:
                self.classes[cd.name] = cd

    def _root_of_class(self, cd: ClassDef, depth: int = 0) -> str:
        for b in cd.bases:
            if b in ROOTS:
                return b
        for b in cd.bases:
            for c in self.all:
                if c.name == b and depth < 8:
                    r = self._root_of_class(c, depth + 1)
                    if r:
                        return r
        return ''

    def _unused_root_of(self, name: str, depth: int = 0) -> str:
        if depth > 8 or name not in self.classes:
            return name if name in ROOTS else ''
        for b in self.classes[name].bases:
            if b in ROOTS:
                return b
            r = self.root_of(b, depth + 1)
            if r:
                return r
        return ''

    def chain(self, cd: ClassDef) -> list[ClassDef]:
        """The class and its in-tree ancestors (most derived first), stopping at the root model class."""
        out, seen = [cd], {cd.name}
        cur = cd
        while True:
            nxt = [b for b in cur.bases if b in self.classes and b not in ROOTS and b not in seen
                   and not re.match(r'^I[A-Z]', b)]
            if not nxt:
                return out
            cur = self.classes[nxt[0]]
            seen.add(cur.name)
            out.append(cur)

    def const(self, cd: ClassDef, expr: str):
        for c in self.chain(cd):
            v = parse_literal(expr, c.consts, self.global_consts)
            if v is not None:
                return v
        return parse_literal(expr, {}, self.global_consts)

    def item_id(self, cd: ClassDef) -> str | None:
        root = cd.kind_root
        if root == 'CardDef':
            m = re.search(r':\s*base\(\s*([^,()]+)', cd.text)
            if m:
                v = self.const(cd, m.group(1))
                return v if isinstance(v, str) else None
            return None
        for c in self.chain(cd):
            if 'Id' in c.props:
                v = self.const(cd, c.props['Id'])
                if isinstance(v, str):
                    return v
        return None

    def concrete(self, root: str) -> dict[str, ClassDef]:
        """id -> class for every non-abstract, non-excluded subclass of root (what the registry discovers)."""
        out = {}
        for cd in self.all:
            if cd.kind_root != root or cd.is_abstract:
                continue
            ev = getattr(cd, 'excluded_version', None)
            if ev and (self.version is None or version_tuple(self.version) < version_tuple(ev)):
                continue  # [VersionExclusive(v)]: content of game version v and later (the registries of v include it)
            ru = getattr(cd, 'rules_until', None)
            if ru:
                until, frm = ru
                v = version_tuple(self.version) if self.version else None
                if v is None or v > version_tuple(until) or (frm and v < version_tuple(frm)):
                    continue  # a frozen copy of rules this table's version does not have
            iid = self.item_id(cd)
            if iid:
                cd.id = iid
                if ru:
                    out[iid] = cd   # the frozen copy replaces the current class for its versions
                else:
                    out.setdefault(iid, cd)
        return out

    def all_methods(self, cd: ClassDef) -> dict[str, list[Method]]:
        """Methods of the class and its in-tree bases (derived first), nested classes included textually."""
        out: dict[str, list[Method]] = {}
        for c in self.chain(cd):
            for k, v in c.methods.items():
                if k not in out:
                    out[k] = list(v)
        return out
