"""Split one big kotor_player2 module into a package, moving code verbatim.

usage: python tools/module_split/split_module.py <repo root> <plan.py>

The plan names the module, the package, where each top-level def goes, and which methods of the big class go to
which mixin. Every statement that is not a def or class goes to the plan's `data_module`. Each moved piece keeps its
exact source lines, including the comments and blank lines in front of it. The old module becomes a thin front that
re-exports every name it used to define, so `from .mod import X` and `mod.X` keep working.

Nothing here changes behaviour: tools/module_split/verify_split.py then proves every function's syntax tree is unchanged.
"""
import ast
import importlib.util
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('plan', sys.argv[2])
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)
P = plan.PLAN

MOD, PKG, CLS = P['module'], P['package'], P.get('class')
src_path = ROOT / 'kotor_player2' / f'{MOD}.py'
src = src_path.read_text(encoding='utf-8')
assert '\r\n' not in src, 'expected LF source'
lines = src.split('\n')
tree = ast.parse(src)


# Relative imports inside functions now sit one package deeper: `from . import x` becomes `from .. import x`.
top_ids = {id(n) for n in tree.body}
for node in ast.walk(tree):
    if isinstance(node, ast.ImportFrom) and node.level and id(node) not in top_ids:
        row = lines[node.lineno - 1]
        head = row[node.col_offset:]
        assert head.startswith('from ') and head[5:].lstrip().startswith('.'), f'odd import at {node.lineno}'
        dots = node.col_offset + 5 + (len(head[5:]) - len(head[5:].lstrip()))
        lines[node.lineno - 1] = row[:dots] + '.' + row[dots:]
        print(f'  nested relative import moved one level deeper at line {node.lineno}')


def seg(a, b):
    """1-based inclusive line range as text."""
    return '\n'.join(lines[a - 1:b])


def bound_names(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [x.id for tg in node.targets for x in ast.walk(tg) if isinstance(x, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def used_names(node):
    return {x.id for x in ast.walk(node) if isinstance(x, ast.Name)}


# ---- header: docstring and imports
body = list(tree.body)
doc_node = body[0] if isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], 'value', None), ast.Constant) else None
imports = [n for n in body if isinstance(n, (ast.Import, ast.ImportFrom))]
last_import_end = max(n.end_lineno for n in imports)
for n in body:
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        continue
    if n is doc_node:
        continue
    assert n.lineno > last_import_end, f'code before the last import at line {n.lineno}'

import_of = {}   # name -> import statement text for a module one level deeper
future = False
for n in imports:
    if isinstance(n, ast.ImportFrom) and n.module == '__future__':
        future = True
        continue
    for a in n.names:
        name = a.asname or a.name.split('.')[0]
        if isinstance(n, ast.ImportFrom):
            lvl = n.level + 1 if n.level else 0
            import_of[name] = ast.unparse(ast.ImportFrom(module=n.module, names=[ast.alias(a.name, a.asname)], level=lvl))
        else:
            import_of[name] = ast.unparse(ast.Import(names=[ast.alias(a.name, a.asname)]))

# ---- assign every top-level node to a target module
top_target = {}
for mod_name, names in P['top'].items():
    for nm in names:
        assert nm not in top_target, f'{nm} planned twice'
        top_target[nm] = mod_name

method_target = {}
mixin_of = {}
for mod_name, (mixin, doc, names) in P.get('methods', {}).items():
    mixin_of[mod_name] = (mixin, doc)
    for nm in names:
        assert nm not in method_target, f'method {nm} planned twice'
        method_target[nm] = mod_name

pieces = defaultdict(list)       # module -> [(order, text, node)]
defined_in = {}                  # top-level name -> module
class_node = None
prev_end = last_import_end
for n in body:
    if n is doc_node or isinstance(n, (ast.Import, ast.ImportFrom)):
        continue
    start = prev_end + 1
    if isinstance(n, ast.ClassDef) and n.name == CLS:
        class_node = n
        class_lead = (start, (n.decorator_list[0].lineno if n.decorator_list else n.lineno) - 1)
        prev_end = n.end_lineno
        defined_in[CLS] = P['composite']
        continue
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        assert n.name in top_target, f'no plan for top-level {n.name} (line {n.lineno})'
        target = top_target.pop(n.name)
    else:
        target = next((P['data_to'][nm] for nm in bound_names(n) if nm in P.get('data_to', {})), P['data_module'])
    pieces[target].append((n.lineno, seg(start, n.end_lineno), n))
    for nm in bound_names(n):
        defined_in[nm] = target
    prev_end = n.end_lineno
assert not top_target, f'planned but not found: {sorted(top_target)}'
trailing = seg(prev_end + 1, len(lines)).strip()
assert not trailing, f'unexpected trailing text: {trailing[:80]}'

# ---- class body: docstring/attributes stay on the composite, methods go to mixins
class_keep = []
if CLS:
    assert class_node is not None, f'class {CLS} not found'
    assert not class_node.keywords and not class_node.decorator_list, 'class shape not handled'
    old_bases = [ast.unparse(b) for b in class_node.bases]
    # the class header may span lines (one base per line): the body starts after the line that closes it with ':'
    cprev = max([b.end_lineno for b in class_node.bases] + [class_node.lineno])
    while not lines[cprev - 1].split('#')[0].rstrip().endswith(':'):
        cprev += 1
    for n in class_node.body:
        start = cprev + 1
        first = n.decorator_list[0].lineno if getattr(n, 'decorator_list', None) else n.lineno
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert n.name in method_target, f'no plan for method {n.name} (line {n.lineno})'
            target = method_target.pop(n.name)
            pieces[target].append((n.lineno, seg(start, n.end_lineno), n))
        else:
            class_keep.append((n.lineno, seg(start, n.end_lineno), n))
        cprev = n.end_lineno
    assert not method_target, f'planned methods not found: {sorted(method_target)}'

# ---- imports each module needs
module_names = set(import_of) | set(defined_in)
deps = defaultdict(set)
needs = {}
for mod_name, plist in pieces.items():
    used = set()
    own = set()
    for _, _, node in plist:
        used |= used_names(node)
        own |= set(bound_names(node)) if mod_name not in mixin_of else set()
    want = sorted((used & module_names) - own - set(P.get('deferred', {}).get(mod_name, {})))
    needs[mod_name] = want
    for nm in want:
        if nm in defined_in and defined_in[nm] != mod_name:
            deps[mod_name].add(defined_in[nm])
composite = P['composite'] if CLS else None
if CLS:
    for mod_name in mixin_of:
        tops = [nd for _, _, nd in pieces.get(mod_name, []) if not isinstance(nd, (ast.FunctionDef, ast.AsyncFunctionDef))
                or nd not in class_node.body]
        assert not tops, f'{mod_name} is a mixin module and cannot also hold top-level code'
    deps[composite] |= set(mixin_of)
    comp_used = set()
    for _, _, nd in class_keep:
        comp_used |= used_names(nd)
    for b in class_node.bases:
        comp_used |= used_names(b)
    needs[composite] = sorted(comp_used & module_names)
    for nm in needs[composite]:
        if nm in defined_in and defined_in[nm] != composite:
            deps[composite].add(defined_in[nm])

# ---- refuse cycles: the package must import in layers
def find_cycle():
    color = {}
    stack = []

    def dfs(u):
        color[u] = 1
        stack.append(u)
        for v in sorted(deps.get(u, ())):
            if color.get(v) == 1:
                return stack[stack.index(v):] + [v]
            if color.get(v) is None:
                c = dfs(v)
                if c:
                    return c
        stack.pop()
        color[u] = 2
        return None

    for u in sorted(set(deps) | set(pieces)):
        if color.get(u) is None:
            c = dfs(u)
            if c:
                return c
    return None


cyc = find_cycle()
if cyc:
    print('IMPORT CYCLE:', ' -> '.join(cyc))
    for a, b in zip(cyc, cyc[1:]):
        print(f'  {a} uses from {b}:', sorted(nm for nm in needs.get(a, []) if defined_in.get(nm) == b))
    sys.exit(2)

# ---- write the package
pkg_dir = ROOT / 'kotor_player2' / PKG
assert not (ROOT / 'kotor_player2' / f'{PKG}.py').exists(), f'{PKG}.py exists: the package would shadow it'
pkg_dir.mkdir(exist_ok=True)
(pkg_dir / '__init__.py').write_text(f'"""{P["package_doc"]}"""\n', encoding='utf-8', newline='\n')


def import_block(mod_name, want):
    out = ['from __future__ import annotations', '']
    ext = sorted({import_of[nm] for nm in want if nm in import_of and nm not in defined_in},
                 key=lambda s: (s.startswith('from .'), s))
    out += ext
    by_mod = defaultdict(list)
    for nm in want:
        if nm in defined_in and defined_in[nm] != mod_name:
            by_mod[defined_in[nm]].append(nm)
    if by_mod and ext:
        out.append('')
    for m in sorted(by_mod):
        names = sorted(by_mod[m])
        if len(names) == 1:
            out.append(f'from .{m} import {names[0]}')
        else:
            out.append(f'from .{m} import (\n' + ''.join(f'    {x},\n' for x in names) + ')')
    return '\n'.join(out).rstrip() + '\n'


written = []
for mod_name, plist in pieces.items():
    plist.sort(key=lambda t: t[0])
    doc = P['docs'].get(mod_name) or (mixin_of.get(mod_name, (None, None))[1])
    assert doc, f'no docstring for module {mod_name}'
    text = f'"""{doc}"""\n' + import_block(mod_name, needs[mod_name])
    for nm, home in sorted(P.get('deferred', {}).get(mod_name, {}).items()):
        text += (f'\n\ndef {nm}(*args, **kwargs):\n'
                 f'    """Lives in {home}.py, which imports this package\'s manager, so it is looked up when called."""\n'
                 f'    from .{home} import {nm} as real\n'
                 f'    return real(*args, **kwargs)\n')
    if mod_name in mixin_of:
        mixin, mdoc = mixin_of[mod_name]
        text += f'\n\nclass {mixin}:\n    """{mdoc}"""\n'
        for i, (_, piece, _) in enumerate(plist):
            text += ('\n' + piece.lstrip('\n') if i == 0 else piece).rstrip() + '\n'
    else:
        for i, (_, piece, _) in enumerate(plist):
            text += ('\n\n' + piece.lstrip('\n') if i == 0 else piece).rstrip() + '\n'
    text = text.rstrip() + '\n'
    (pkg_dir / f'{mod_name}.py').write_text(text, encoding='utf-8', newline='\n')
    written.append((mod_name, text.count('\n')))

if CLS:
    lead = seg(*class_lead).strip('\n') if class_lead[1] >= class_lead[0] else ''
    # The new mixins hold what used to be the class body, so they come before the class's old bases: lookups resolve
    # exactly as before (class body first, then the old bases in their old order).
    mix = [mixin_of[m][0] for m in P['mixin_order']] + old_bases
    assert sorted(P['mixin_order']) == sorted(mixin_of), 'mixin_order must list every mixin module'
    text = f'"""{P["docs"][composite]}"""\n' + import_block(composite, needs[composite]).rstrip() + '\n'
    text += ''.join(f'from .{m} import {mixin_of[m][0]}\n' for m in sorted(P['mixin_order']))
    text += '\n\n' + (lead + '\n' if lead else '')
    text += f'class {CLS}(\n' + ''.join(f'    {x},\n' for x in mix) + '):\n'
    for i, (_, piece, _) in enumerate(class_keep):
        text += (piece.lstrip('\n') if i == 0 else piece).rstrip() + '\n'
    if not class_keep:
        text += '    pass\n'
    (pkg_dir / f'{composite}.py').write_text(text, encoding='utf-8', newline='\n')
    written.append((composite, text.count('\n')))

# ---- the front module: same docstring, every old name re-exported
exports = defaultdict(list)
for nm, m in defined_in.items():
    exports[m].append(nm)
front = (seg(doc_node.lineno, doc_node.end_lineno) + '\n\n' if doc_node else '')
front += f'# The code lives in the {PKG}/ package, one module per concern. This module keeps the old import path\n'
front += f'# (`from .{MOD} import X`, `{MOD}.X`) working; add new code to the module for its concern.\n'
front += 'from __future__ import annotations\n\n'
if P.get('keep_imports'):
    # Other code reaches some of these through this module (`sandbox_server.X`), so the old imports stay here too.
    front += '# ruff: noqa: F401\n'
    for n in imports:
        if isinstance(n, ast.ImportFrom) and n.module == '__future__':
            continue
        front += seg(n.lineno, n.end_lineno) + ('  # noqa: F401' if n.lineno == n.end_lineno else '') + '\n'
    front += '\n'
order = ([P['data_module']] if P['data_module'] in exports else []) + [m for m in P['front_order'] if m != P['data_module']]
assert sorted(order) == sorted(exports), f'front_order mismatch: {sorted(set(exports) ^ set(order))}'
for m in order:
    names = sorted(exports[m], key=lambda s: (s.lstrip('_').lower(), s))
    front += f'from .{PKG}.{m} import (  # noqa: F401\n' + ''.join(f'    {x},\n' for x in names) + ')\n'
src_path.write_text(front, encoding='utf-8', newline='\n')

for m, n in sorted(written, key=lambda t: -t[1]):
    print(f'{n:6d}  {PKG}/{m}.py')
print(f'{front.count(chr(10)):6d}  {MOD}.py (front)')
