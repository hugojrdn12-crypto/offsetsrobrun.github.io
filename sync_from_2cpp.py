#!/usr/bin/env python3
"""Resolve the Rob Run offsets from a fresh Il2CppDumper output.

Reads 2cpp/out/dump.cs + script.json, applies offset-map.json, and reports
which offsets changed.  Writes a generated offsets.h only when --emit is
given; the PowerShell wrapper then feeds it to sync.ps1.
"""
import argparse
import json
import os
import re
import sys

CLASS_RE = re.compile(
    r'^(?P<indent>\s*)(?P<mods>(?:(?:public|private|protected|internal|sealed|abstract|static|readonly|partial|new)\s+)*)'
    r'(?P<kind>class|struct|interface|enum)\s+(?P<name>[^\s:]+)'
    r'(?:\s*:\s*(?P<bases>[^/]+?))?\s*//\s*TypeDefIndex:\s*(?P<tdi>\d+)')
FIELD_RE = re.compile(
    r'^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|readonly|static|const|volatile|new)\s+)*'
    r'(?P<type>[A-Za-z_][\w\.<>,\[\]\s\?]*?)\s+(?P<name>[<>A-Za-z_][\w<>\.]*)\s*;\s*//\s*(?P<off>0x[0-9A-Fa-f]+)')
RVA_RE = re.compile(
    r'^\s*//\s*RVA:\s*(?P<rva>0x[0-9A-Fa-f]+)\s+Offset:\s*(?P<off>0x[0-9A-Fa-f]+)')
METHOD_RE = re.compile(r'^\s*(?:\S.*?\s+)?(?P<name>[A-Za-z_\.~][\w\.]*(?:<[^>]*>)?)\s*\(')
DECL_RE = re.compile(r'constexpr\s+std::uintptr_t\s+(\w+)\s*=\s*([^;]+);(?:\s*//\s*(.*))?')


def brace_delta(s):
    s = re.sub(r'//.*$', '', s)
    return s.count('{') - s.count('}')


def parse_dump(path):
    classes = {}
    ns = ''
    cur = None
    depth = 0
    opened = False
    pending_rva = None
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if line.startswith('// Namespace:'):
                ns = line.split(':', 1)[1].strip()
                cur = None
                continue
            m = CLASS_RE.match(line)
            if m:
                name = m.group('name')
                full = (ns + '.' + name) if ns else name
                if full in classes:
                    i = 2
                    while f'{full}#{i}' in classes:
                        i += 1
                    full = f'{full}#{i}'
                cur = {'name': name, 'full': full, 'kind': m.group('kind'),
                       'tdi': int(m.group('tdi')), 'fields': [], 'methods': []}
                classes[full] = cur
                depth = brace_delta(line)
                pending_rva = None
                opened = '{' in re.sub(r'//.*$', '', line)
                continue
            if cur is not None:
                mr = RVA_RE.match(line)
                if mr:
                    pending_rva = mr.group('rva')
                elif pending_rva:
                    mm = METHOD_RE.match(line)
                    if mm:
                        cur['methods'].append({'name': mm.group('name'), 'rva': pending_rva})
                    pending_rva = None
                else:
                    fm = FIELD_RE.match(line)
                    if fm:
                        cur['fields'].append({
                            'name': fm.group('name'),
                            'type': fm.group('type').strip(),
                            'offset': int(fm.group('off'), 16),
                        })
                depth += brace_delta(line)
                if '{' in re.sub(r'//.*$', '', line):
                    opened = True
                if opened and depth <= 0:
                    cur = None
    return classes


def load_script(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        data = json.load(f)
    tis = {}
    for e in data.get('ScriptMetadata', []):
        n = e['Name']
        if n.endswith('_TypeInfo'):
            tis[n[:-len('_TypeInfo')]] = e['Address']
    methods = {}
    for m in data.get('ScriptMethod', []):
        methods.setdefault(m['Name'], []).append(
            {'addr': m['Address'], 'sig': m.get('Signature', '')})
    return tis, methods


def parse_value(s):
    s = str(s).strip()
    return int(s, 16) if s.lower().startswith('0x') else int(s)


def find_field(cls, member):
    variants = {member, f'<{member}>k__BackingField', '_' + member}
    for f in cls['fields']:
        if f['name'] in variants:
            return f
    low = member.lower()
    alt = {low, f'<{low}>k__backingfield', '_' + low}
    for f in cls['fields']:
        if f['name'].lower() in alt:
            return f
    return None


def resolve(mapping, classes, tis, methods):
    values = {}
    errors = []
    sources = {}

    def cls_for(name):
        if name in classes:
            return classes[name]
        for full, c in classes.items():
            if full.split('#')[0] == name:
                return c
        return None

    for key, cls in mapping.get('typeinfo', {}).items():
        if cls in tis:
            values[key] = tis[cls]
            sources[key] = f'{cls}_TypeInfo'
        else:
            errors.append(f'{key}: TypeInfo introuvable pour {cls}')

    for key, spec in mapping.get('method', {}).items():
        full = spec['class'] + '$$' + spec['name']
        hits = list(methods.get(full, []))
        if spec.get('sig'):
            hits = [h for h in hits if spec['sig'] in h['sig']]
        if spec.get('sig_not'):
            hits = [h for h in hits if spec['sig_not'] not in h['sig']]
        if len(hits) == 1:
            values[key] = hits[0]['addr']
            sources[key] = full
        elif not hits:
            errors.append(f'{key}: methode introuvable {full}')
        else:
            errors.append(f'{key}: methode ambigue {full} ({len(hits)} candidats)')

    for key, pair in mapping.get('field', {}).items():
        cls_name, member = pair
        c = cls_for(cls_name)
        if not c:
            errors.append(f'{key}: classe introuvable {cls_name}')
            continue
        f = find_field(c, member)
        if not f:
            errors.append(f'{key}: champ introuvable {cls_name}.{member}')
            continue
        values[key] = f['offset']
        sources[key] = f"{cls_name}.{f['name']}"

    for key, spec in mapping.get('derived', {}).items():
        anchor = spec['anchor']
        if anchor not in values:
            if anchor in mapping.get('literal', []):
                continue
            errors.append(f'{key}: ancre non resolue {anchor}')
            continue
        values[key] = values[anchor] + parse_value(spec['delta'])
        sources[key] = f"{anchor}+{spec['delta']}"

    return values, sources, errors


def fmt_like(value, old_raw):
    return ('0x%X' % value) if str(old_raw).strip().lower().startswith('0x') else str(value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument('--dump', default=None)
    ap.add_argument('--map', default=None)
    ap.add_argument('--emit', default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    dump = os.path.abspath(args.dump or os.path.join(root, '2cpp', 'out'))
    map_path = os.path.abspath(args.map or os.path.join(root, 'offset-map.json'))
    h_path = os.path.join(root, 'Offsets.h')
    if not os.path.exists(h_path):
        h_path = os.path.join(root, 'offsets.hpp')

    dump_cs = os.path.join(dump, 'dump.cs')
    script_json = os.path.join(dump, 'script.json')
    for p in (dump_cs, script_json, map_path, h_path):
        if not os.path.exists(p):
            sys.exit(f'manquant: {p}')

    raw = open(h_path, encoding='utf-8').read()
    decls = DECL_RE.findall(raw)
    if not decls:
        sys.exit('aucune declaration constexpr trouvee dans Offsets.h')

    mapping = json.load(open(map_path, encoding='utf-8'))

    print('parse dump.cs ...', flush=True)
    classes = parse_dump(dump_cs)
    print('parse script.json ...', flush=True)
    tis, methods = load_script(script_json)
    print(f'  {len(classes)} classes, {len(tis)} TypeInfo, {len(methods)} methodes\n')

    resolved, sources, errors = resolve(mapping, classes, tis, methods)
    if errors:
        print('ERREURS DE MAPPING:')
        for e in errors:
            print('  -', e)
        sys.exit(1)

    out_rows = []
    changed = []
    for key, old_raw, note in decls:
        old_val = parse_value(old_raw)
        if key in resolved:
            new_val = resolved[key]
            out_rows.append((key, fmt_like(new_val, old_raw), note))
            if new_val != old_val:
                changed.append((key, old_raw.strip(), fmt_like(new_val, old_raw), sources.get(key, '')))
        else:
            out_rows.append((key, old_raw.strip(), note))

    literal = set(mapping.get('literal', []))
    mapped = set(resolved)
    unmapped = [k for k, _, _ in decls if k not in mapped and k not in literal]

    print(f'resolus : {len(mapped)} / {len(decls)}')
    print(f'changes : {len(changed)}')
    print(f'constantes conservees : {len([k for k,_,_ in decls if k in literal])}')
    print(f'non mappes (conserves) : {len(unmapped)}')

    if changed:
        print('\n--- CHANGEMENTS ---')
        for key, old, new, src in changed:
            print(f'  {key:<22} {old:<10} -> {new:<10}  {src}')

    if unmapped:
        print('\n--- NON MAPPES (valeur actuelle conservee) ---')
        for i in range(0, len(unmapped), 6):
            print('  ' + '  '.join(unmapped[i:i + 6]))

    if args.emit:
        lines = ['#pragma once', '#include <cstdint>', '', 'namespace off {']
        for key, val, note in out_rows:
            suffix = f' // {note}' if note else ''
            lines.append(f'    constexpr std::uintptr_t {key} = {val};{suffix}')
        lines.append('}')
        with open(args.emit, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(lines) + '\n')
        print(f'\nsource generee: {args.emit}')

    if not changed and args.emit:
        print('aucun offset change (le fichier genere est identique au courant).')


if __name__ == '__main__':
    main()
