"""Prove a split moved code without changing it.

usage: python verify_split.py <repo root> <plan.py>

Compares the module as committed (git HEAD) with the new package + front module:
- every top-level def/class and every method of the big class appears exactly once, with an identical syntax tree;
- every other top-level statement is in the data module, identical and in the same order;
- the composite class keeps the old class body (docstring/attributes) and inherits the mixins in plan order;
- every comment of the old file is still somewhere in the new files;
- the front module re-exports every name the old module defined, and importing it gives a class with every method.
"""
import ast
import importlib
import importlib.util
import io
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location('plan', sys.argv[2])
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)
P = plan.PLAN
MOD, PKG, CLS = P['module'], P['package'], P.get('class')
deferred = {m: set(v) for m, v in P.get('deferred', {}).items()}

old_src = subprocess.run(['git', 'show', f'HEAD:kotor_player2/{MOD}.py'], cwd=ROOT, capture_output=True, text=True,
                         encoding='utf-8', check=True).stdout
old = ast.parse(old_src)
# The splitter moves relative imports inside functions one package deeper (`from .` -> `from ..`): same target module.
_top = {id(n) for n in old.body}
for _n in ast.walk(old):
    if isinstance(_n, ast.ImportFrom) and _n.level and id(_n) not in _top:
        _n.level += 1
pkg_dir = ROOT / 'kotor_player2' / PKG
new_files = {p.stem: p.read_text(encoding='utf-8') for p in sorted(pkg_dir.glob('*.py'))}
front_src = (ROOT / 'kotor_player2' / f'{MOD}.py').read_text(encoding='utf-8')
problems = []


def dump(n):
    return ast.dump(n, include_attributes=False)


def is_doc(n):
    return isinstance(n, ast.Expr) and isinstance(getattr(n, 'value', None), ast.Constant) and isinstance(n.value.value, str)


def bound(n):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, ast.Assign):
        return [x.id for tg in n.targets for x in ast.walk(tg) if isinstance(x, ast.Name)]
    if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
        return [n.target.id]
    return []


old_defs, old_methods, old_class_other, old_stmts, old_bound = {}, {}, [], [], set()
old_bases = []
for i, n in enumerate(old.body):
    if (i == 0 and is_doc(n)) or isinstance(n, (ast.Import, ast.ImportFrom)):
        continue
    old_bound |= set(bound(n))
    if isinstance(n, ast.ClassDef) and n.name == CLS:
        for m in n.body:
            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                old_methods[m.name] = dump(m)
            else:
                old_class_other.append(dump(m))
        old_bases = [ast.unparse(b) for b in n.bases]
    elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        old_defs[n.name] = dump(n)
    else:
        home = next((P.get('data_to', {})[x] for x in bound(n) if x in P.get('data_to', {})), P['data_module'])
        old_stmts.append((home, dump(n)))

mixin_names = {v[0]: k for k, v in P.get('methods', {}).items()}
new_defs, new_methods, new_stmts = {}, {}, []
composite_bases, composite_other = None, []
for stem, text in new_files.items():
    t = ast.parse(text)
    for i, n in enumerate(t.body):
        if (i == 0 and is_doc(n)) or isinstance(n, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(n, ast.ClassDef) and n.name in mixin_names:
            if mixin_names[n.name] != stem:
                problems.append(f'mixin {n.name} in {stem}.py, planned for {mixin_names[n.name]}.py')
            for j, m in enumerate(n.body):
                if j == 0 and is_doc(m):
                    continue
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    new_methods.setdefault(m.name, []).append((stem, dump(m)))
                else:
                    problems.append(f'unexpected statement in mixin {n.name}: {ast.unparse(m)[:60]}')
        elif isinstance(n, ast.ClassDef) and n.name == CLS and stem == P.get('composite'):
            composite_bases = [ast.unparse(b) for b in n.bases]
            composite_other = [dump(m) for m in n.body]
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if n.name in deferred.get(stem, ()):
                continue
            new_defs.setdefault(n.name, []).append((stem, dump(n)))
        elif stem == P['data_module'] or stem in set(P.get('data_to', {}).values()):
            new_stmts.append((stem, dump(n)))
        else:
            problems.append(f'{stem}.py: unexpected top-level statement {ast.unparse(n)[:60]}')


def compare(kind, olds, news):
    for name, d in olds.items():
        got = news.get(name, [])
        if len(got) != 1:
            problems.append(f'{kind} {name}: found {len(got)} times ({[s for s, _ in got]})')
        elif got[0][1] != d:
            problems.append(f'{kind} {name} in {got[0][0]}.py differs from the original')
    for name in set(news) - set(olds):
        problems.append(f'new {kind} {name} not in the original')


compare('def', old_defs, new_defs)
compare('method', old_methods, new_methods)
if sorted(old_stmts, key=lambda t: t[0]) != sorted(new_stmts, key=lambda t: t[0]) or         any([d for h, d in old_stmts if h == m] != [d for h, d in new_stmts if h == m] for m in {h for h, _ in old_stmts}):
    problems.append(f'data statements differ: {len(old_stmts)} old vs {len(new_stmts)} new (or order/content)')
if CLS:
    want_bases = [P['methods'][m][0] for m in P['mixin_order']] + old_bases
    if composite_bases != want_bases:
        problems.append(f'composite bases {composite_bases} != {want_bases}')
    if composite_other != old_class_other:
        problems.append('composite class body differs from the old class body (docstring/attributes)')


def comments(text):
    out = Counter()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            out[tok.string.strip()] += 1
    return out


old_c = comments(old_src)
new_c = Counter()
for text in list(new_files.values()) + [front_src]:
    new_c += comments(text)
missing = old_c - new_c
if missing:
    problems.append(f'comments lost: {list(missing.items())[:5]}')

front = ast.parse(front_src)
exported = {a.asname or a.name for n in front.body if isinstance(n, ast.ImportFrom) for a in n.names}
if P.get('keep_imports'):
    for _n in old.body:
        if isinstance(_n, (ast.Import, ast.ImportFrom)) and getattr(_n, 'module', None) != '__future__':
            old_bound |= {(_a.asname or _a.name.split('.')[0]) for _a in _n.names}
    exported |= {(a.asname or a.name.split('.')[0]) for n in front.body if isinstance(n, ast.Import) for a in n.names}
lost = sorted(old_bound - exported)
if lost:
    problems.append(f'front module no longer exports: {lost[:10]}')

sys.path.insert(0, str(ROOT))
modobj = importlib.import_module(f'kotor_player2.{MOD}')
for name in sorted(old_bound):
    if not hasattr(modobj, name):
        problems.append(f'kotor_player2.{MOD}.{name} missing at runtime')
if CLS:
    klass = getattr(modobj, CLS)
    for m in old_methods:
        if m not in klass.__dict__ and not any(m in b.__dict__ for b in klass.__mro__[1:-1]):
            problems.append(f'{CLS}.{m} missing at runtime')

print(f'old: {len(old_defs)} defs, {len(old_methods)} methods, {len(old_stmts)} data statements, '
      f'{sum(old_c.values())} comments; new files: {len(new_files)}')
if problems:
    print('PROBLEMS:')
    for p in problems:
        print(' -', p)
    sys.exit(1)
print('IDENTICAL: every def, method, data statement and comment moved unchanged; all names re-exported.')
