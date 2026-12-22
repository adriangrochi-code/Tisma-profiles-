#!/usr/bin/env python3
"""Checks a converted profile pack (tools/convert.py) for the mistakes that a conversion can make without failing:

- an empty compatible set, or an entry that points to a set that is not there;
- different printer models that share one start G-code by accident: the text does not come from the model's source
  as its program reads it (the converter fell back to a converted bundle whose source program it can read, as when
  every Bambu Lab printer got the shared base's start G-code). Models that share the vendor-wide base of an
  OrcaSlicer-style source (fdm_machine_common) because they have none of their own there are listed as notes;
- a print profile without "nozzle" when its name or its condition gives one;
- a printer G-code block without its dialect, or with a template that is not text;
- a filament of the OrcaSlicer family whose G-code comes from the converted bundle instead of its source program;
- a print profile for one nozzle that fits printers with another nozzle;
- a printer variant of index.json that no vendor lists;
- with --community, a community printer file that names no model of the pack;
- a printer's default filament, print or resin that is not in the pack, or that does not fit the printer while
  another one does, and an FFF variant that no filament or print fits;
- a printer of the OrcaSlicer family without a translated value that its source program's preset gives (its
  gcode.values) and its bundle lost;
- a bed converted from UltiMaker Cura whose plate (faces up within 3 mm of Z 0) is not under half the bed;
- a translation table (translation/<dialect>.json) that is malformed, that disagrees with the PrusaSlicer one, or
  that does not give, applied to a profile's "original", the profile's settings (the converter's translation).

Usage: check_pack.py <pack dir> [--report FILE] [--community DIR]
Exits with 1 and lists the problems when there are any.
"""

import argparse
import collections
import json
import os
import re
import sys

import cura_platform
import translation
import upstream

CURA_EXPRESSION_TEXT = re.compile(r"^'[^']*'\s*\+")
COMMAND = re.compile(r'(?:^|\s)[GMT]\d+\b')  # a G-code command word
NOZZLE_CONDITION = re.compile(r'(?:^|\band\b|&&|\()\s*nozzle_diameter\[0\]\s*==\s*"?(\d+(?:\.\d+)?)"?\s*'
                              r'(?=\)|\band\b|&&|$)')
NOZZLE_NAME = re.compile(r'(?i)(?<![\d.])(\d+(?:\.\d+)?)\s*(?:mm)?\s*nozzle\b|\bnozzle\s*(\d+(?:\.\d+)?)(?![\d.])')
DIALECTS = ('prusaslicer', 'orcaslicer', 'crealityprint', 'elegooslicer', 'cura')
SOURCE_PROGRAMS = ('orcaslicer', 'crealityprint', 'elegooslicer', 'cura')  # the ones the converter reads
VENDOR_ROOT = re.compile(r'(^|/)fdm_machine_common\.json$')


def check_community_filaments(pack, community, problems, counts, notes):
    """A community filament with pack_filament names a filament of the pack; its profile's nozzle and bed temperatures
    against the manufacturer's ranges (docs/COMMUNITY.md): outside them is a note, not a failure (the profile keeps its
    source program's values)."""
    entries = {}
    vendors = os.path.join(pack, 'vendors')
    for vid in os.listdir(vendors):
        folder = os.path.join(vendors, vid, 'filaments')
        if not os.path.isdir(folder):
            continue
        for f in os.listdir(folder):
            e = load(pack, os.path.join('vendors', vid, 'filaments', f))
            entries.setdefault((vid, e['profile']['name']), e)
    for root, _, files in os.walk(os.path.join(community, 'filaments')):
        for f in sorted(files):
            if not f.endswith('.json'):
                continue
            path = os.path.join(root, f)
            d = json.load(open(path, encoding='utf-8'))
            counts['community filaments'] += 1
            links = d.get('pack_filament') or []
            for pf in links if isinstance(links, list) else [links]:
                e = entries.get((pf.get('bundle'), pf.get('name')))
                if e is None:
                    problems['community filament without a filament of the pack'].append(
                        '%s (%s, %s)' % (path, pf.get('bundle'), pf.get('name')))
                    continue
                check_ranges(d, pf, e, notes)


def check_ranges(d, pf, e, notes):
    """Notes a filament profile's temperatures outside its manufacturer's ranges (community data)."""
    variables = (e['profile']['settings'].get('machine') or {}).get('variables') or {}
    for item in d['data']:
        for key, names in (('filament.nozzle_temperature_range', ('temperature', 'first_layer_temperature')),
                           ('filament.bed_temperature_range', ('bed_temperature',
                                                               'first_layer_bed_temperature'))):
            if item['key'] != key:
                continue
            low, high = item['value']
            if low == high:  # one recommended value, not a range: no note
                continue
            for name in names:
                try:
                    v = float(str(variables.get(name, '')).split(',')[0])
                except ValueError:
                    continue
                if not low <= v <= high:
                    notes['profile temperature outside the manufacturer\'s range'].append(
                        '%s: %s %g, the sheet %g-%g' % (pf['name'], name, v, low, high))


def load(pack, rel):
    with open(os.path.join(pack, rel), encoding='utf-8') as f:
        return json.load(f)


def merged_block(common, own):
    out = {}
    for part in (common or {}, own or {}):
        for k, v in part.items():
            if isinstance(v, dict):
                out.setdefault(k, {}).update(v)
            else:
                out[k] = v
    return out


def nozzle_said(entry):
    """The nozzle that a print profile's name or condition gives, or None."""
    cond = str(entry.get('original', {}).get('compatible_printers_condition', '')).strip().strip('"')
    if ' or ' not in cond and '||' not in cond:
        found = {float(x) for x in NOZZLE_CONDITION.findall(cond)}
        if len(found) == 1:
            return found.pop()
    found = {float(a or b) for a, b in NOZZLE_NAME.findall(entry['profile']['name'])}
    if len(found) == 1 and 0.1 <= next(iter(found)) <= 3:
        return found.pop()
    return None


def prune(d):
    """Removes the groups left empty."""
    for k in list(d):
        if isinstance(d[k], dict):
            prune(d[k])
            if not d[k]:
                del d[k]


KINDS = {'filaments': 'filament', 'prints': 'print', 'resins': 'sla_material', 'resin_prints': 'sla_print'}
GROUPS = ('translated', 'similar', 'none')


# REPEATED_VALUE
#   An option with one value per extruder, all the same, as a PrusaSlicer bundle writes it: "1,1", "100,100",
#   "PLA,PLA". It means the same as the single value. Point lists ("0x0,200x0") do not repeat one item.
REPEATED_VALUE = re.compile(r'([^,;"]+)(,\1)+')

# EXTRUDER_COUNT_KEYS
#   Options whose number of values says how many extruders a printer has ("0.4,0.4" is two): never written once.
EXTRUDER_COUNT_KEYS = frozenset(('nozzle_diameter', 'extruder_offset'))


def one_extruder(original):
    """original with each value repeated per extruder written once ({key: text}); None when it has none."""
    out, changed = {}, False
    for key, value in original.items():
        m = REPEATED_VALUE.fullmatch(value.strip()) if isinstance(value, str) and key not in EXTRUDER_COUNT_KEYS \
            else None
        out[key] = m.group(1) if m else value
        changed = changed or bool(m)
    return out if changed else None


def same_for_one_extruder(kind, original, where, problems, counts, nozzle=None):
    """A value repeated per extruder gives the same settings as the single value.

    The two LNL3D filaments had "cooling = 1,1" read as "no" and their part fan at 0; re-translating the pack's own
    values cannot find that, since the converter and the check read them alike. Lists that the engine takes whole
    (machine limits, per-extruder arrays) are compared by their first item."""
    # Resin printers have no extruders: their "1,1,1" is the correction of the X, Y and Z scale, three values.
    single = None if kind in ('sla_material', 'sla_print', 'printer_sla') else one_extruder(original)
    if single is None:
        return

    def firsts(o):
        if isinstance(o, dict):
            return {k: firsts(v) for k, v in o.items()}
        return firsts(o[0]) if isinstance(o, list) and o else o

    # The G-code templates are texts, not options with one value per extruder: left out of this comparison.
    skip = {'gcode_template': lambda e, c, s: (True, ())}
    both = [firsts(translation.translate(kind, c, nozzle=nozzle, rules=skip)[0]) for c in (original, single)]
    counts['profiles with a value per extruder compared'] += 1
    if both[0] != both[1]:
        keys = sorted('%s.%s' % (g, k) for g in set(both[0]) | set(both[1])
                      if isinstance(both[0].get(g, both[1].get(g)), dict)
                      for k in set(both[0].get(g, {})) | set(both[1].get(g, {}))
                      if both[0].get(g, {}).get(k) != both[1].get(g, {}).get(k))
        problems['value per extruder read as another than the single value'].append('%s: %s' % (where, keys[:6]))


def same_translation(kind, original, settings, where, problems, counts, nozzle=None):
    """The translation table applied to a profile's source values gives the profile's settings."""

    def copy_gcode(e, c, s):  # converted with the engine's simple variables: taken as written
        for key in ('start_gcode', 'end_gcode'):
            if (settings.get('machine') or {}).get(key) is not None:
                s.setdefault('machine', {})[key] = settings['machine'][key]
        return True, ()
    expected, _ = translation.translate(kind, original, nozzle=nozzle, rules={'gcode_template': copy_gcode})
    got = json.loads(json.dumps(settings))
    counts['profiles translated again'] += 1
    same_for_one_extruder(kind, original, where, problems, counts, nozzle=nozzle)
    if expected != got:
        problems['translation table does not give the profile\'s settings'].append(where)


def source_text(v):
    return ','.join(str(x) for x in v) if isinstance(v, list) else '1' if v is True else '0' if v is False else str(v)


def lost_values(original, values):
    """The translated printer options that the bundle lacks and the source program's preset gives, as bundle text."""
    names = {v: k for k, v in upstream.ORCA_TO_PRUSA.items()}
    names.update({'machine_max_feedrate_' + a: 'machine_max_speed_' + a for a in 'xyze'})
    out = {}
    for e in translation.TABLE['printer']:
        for key in (e['from'] if isinstance(e.get('from'), list) else [e.get('from')]):
            if key and key not in original and names.get(key, key) in values:
                out[key] = source_text(values[names.get(key, key)])
    return out


def quoted_texts(d, path=''):
    """Paths of the texts still written with the quotes of the bundle files ("PLA" for PLA)."""
    if isinstance(d, dict):
        for k, v in d.items():
            yield from quoted_texts(v, path + '.' + k if path else k)
    elif isinstance(d, list):
        for v in d:
            yield from quoted_texts(v, path)
    elif isinstance(d, str) and len(d) >= 2 and d[0] == d[-1] == '"':
        yield path


def check_print_nozzles(pack, index, sets, problems, counts):
    """A print profile made for one nozzle fits no printer with another one."""
    nozzle, cache = {}, {}
    for i, ref in enumerate(index['printers']):
        path, vid = ref.split('#', 1)
        if path not in cache:
            cache[path] = load(pack, path)
        doc = cache[path]
        var = next((v for v in doc['variants'] if v['id'] == vid), None)
        n = merged_block(doc['common']['settings'], (var or {}).get('settings')).get('machine', {}).get('nozzle_diameter')
        nozzle[i] = n[0] if isinstance(n, list) else n
    for v in index['vendors']:
        for rel in v['prints']:
            e = load(pack, rel)
            if e.get('nozzle') is None or e.get('compatible') is None:
                continue
            other = sorted({nozzle[i] for i in sets[e['compatible']] if nozzle.get(i) not in (None, e['nozzle'])})
            if other:
                problems['print for one nozzle that fits printers with another'].append(
                    '%s (%s; also %s)' % (rel, e['nozzle'], ', '.join(str(x) for x in other)))


def check_defaults(pack, index, sets, problems, counts, notes=None):
    """Every printer's default profiles exist and fit it."""
    notes = notes if notes is not None else collections.defaultdict(list)
    place = {r: i for i, r in enumerate(index['printers'])}
    cache = {}
    fitting = {}  # (kind, printer number) -> some profile of that kind fits it
    named = collections.defaultdict(list)  # (kind, profile name) -> [(file, compatible set)]
    groups = {'filament': 'filaments', 'print': 'prints', 'resin': 'resins', 'resin_print': 'resin_prints'}
    for kind, group in groups.items():
        for v in index['vendors']:
            for rel in v[group]:
                e = load(pack, rel)
                c = e.get('compatible')
                named[(kind, e['profile']['name'])].append((rel, c))
                for i in (range(len(place)) if c is None else sets[c]):
                    fitting[(kind, i)] = True
    for ref, i in place.items():
        path, vid = ref.split('#', 1)
        if path not in cache:
            cache[path] = load(pack, path)
        var = next((v for v in cache[path]['variants'] if v['id'] == vid), None)
        if var is None:
            problems['index printer that its model file does not have'].append(ref)
            continue
        for path in quoted_texts(var.get('source_defaults') or {}):
            problems['text written with the quotes of the bundle file: source_defaults.' + path].append(ref)
        # The default print the source names, when the pack has it and it fits the printer, is the one chosen.
        said = ((var.get('source_defaults') or {}).get('print') or '').strip('"')
        kind = 'resin_print' if 'resin_print' in (var.get('defaults') or {}) else 'print'
        said = said[:-len(' @Template')] if said.endswith(' @Template') else said
        fits = [r for r, c in named.get((kind, said), []) if c is None or i in sets[c]]
        if fits and not set(fits) & set((var.get('defaults') or {}).get(kind) or []):
            problems['default %s other than the one the source names, which fits' % kind].append(
                '%s: %s' % (ref, said))
        if cache[path].get('technology') == 'fff':
            for kind in ('filament', 'print'):
                if not fitting.get((kind, i)):
                    problems['FFF variant with no compatible %s at all' % kind].append(ref)
        prints_of = set((var.get('defaults') or {}).get('print') or [])
        for rel in (var.get('defaults') or {}).get('filament') or []:
            limited = load(pack, rel).get('compatible_prints') if os.path.exists(os.path.join(pack, rel)) else None
            if limited is not None and prints_of and not prints_of & set(limited):
                problems['default filament for some prints only, not for the default print'].append(
                    '%s -> %s' % (ref, rel))
        for kind, rels in (var.get('defaults') or {}).items():
            for rel in rels:
                counts['printer defaults'] += 1
                if not os.path.exists(os.path.join(pack, rel)):
                    problems['default profile that is not in the pack'].append('%s -> %s' % (ref, rel))
                    continue
                c = load(pack, rel).get('compatible')
                if c is not None and i not in sets[c] and fitting.get((kind, i)):
                    problems['default %s that does not fit its printer, while another one does' % kind].append(
                        '%s -> %s' % (ref, rel))


def check_tables(pack, index, problems, counts):
    tables = {}
    for dialect, rel in (index.get('translation') or {}).items():
        try:
            t = load(pack, rel)
        except (OSError, ValueError):
            problems['translation table missing or not JSON'].append(rel)
            continue
        if t.get('format') != 'tisma-pack-translation' or t.get('dialect') != dialect:
            problems['translation table with a wrong header'].append(rel)
        tables[dialect] = t
        for kind, rows in t.get('kinds', {}).items():
            for key, row in rows.items():
                counts['translation rows'] += 1
                bad = row.get('group') not in GROUPS or (row['group'] == 'none') != (row.get('engine') is None) or \
                    (row['group'] != 'none' and 'how' not in row.get('conversion', {}))
                if bad:
                    problems['malformed translation row'].append('%s %s %s' % (dialect, kind, key))
    if 'prusaslicer' not in tables:
        problems['no prusaslicer translation table'].append('index.json')
        return
    base = tables['prusaslicer']['kinds']
    for dialect, t in tables.items():
        if dialect == 'prusaslicer':
            continue
        for kind, rows in t['kinds'].items():
            for key, row in rows.items():
                p = row.get('prusaslicer')
                ref = base.get(kind, {}).get(p) if p else None
                if ref and (ref['engine'] != row['engine'] or ref['group'] != row['group']):
                    problems['translation row unlike its PrusaSlicer key'].append('%s %s %s' % (dialect, kind, key))


# PUBLISHED_PRINTERS_FILE
#   Every printer identifier ("<model file>#<variant>") of the packs published as the latest release so far. The
#   applications remember the printers their users added by this identifier; one that disappears from the pack
#   without a new identifier in index.json "renamed_printers" (or a reason in "retired_printers") can no longer be
#   updated. After a release, its identifiers are added to the file.
PUBLISHED_PRINTERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'reference',
                                       'published_printers.json')


def check_published_printers(index, problems, counts):
    """Every identifier ever published is still in the pack, renamed to one that is, or retired with a reason.

    index     the pack's index.json.
    problems  receives the identifiers that are lost, and the renamed ones that point outside the pack.
    counts    receives how many identifiers were checked and how many are renamed or retired."""
    if not os.path.isfile(PUBLISHED_PRINTERS_FILE):
        return
    published = json.load(open(PUBLISHED_PRINTERS_FILE, encoding='utf-8'))['printers']
    have = set(index['printers'])
    renamed, retired = index.get('renamed_printers', {}), index.get('retired_printers', {})
    counts['published printer identifiers'] = len(published)
    counts['published identifiers renamed'] = sum(1 for p in published if p in renamed)
    counts['published identifiers retired'] = sum(1 for p in published if p in retired)
    for old, new in renamed.items():
        if new not in have:
            problems['renamed printer whose new identifier is not in the pack'].append('%s -> %s' % (old, new))
    for identifier in published:
        if identifier not in have and identifier not in renamed and identifier not in retired:
            problems['published printer identifier lost: add it to tools/renamed_printers.json'].append(identifier)


def check_number_types(pack, index, problems, counts):
    """A setting that is a number in the pack is a number in every profile, never a text.

    pack, index       the pack's folder and index.json.
    problems, counts  receive the profiles that write as text ("1.75") what the others write as a number (1.75).

    The engine refuses a text there ("machine.filament_diameter: must be a number") and the profile does not load:
    30 filaments were written so. The G-code variables (settings.machine.variables) are texts by design."""
    numbers, texts = set(), collections.defaultdict(list)

    def walk(node, path, where):
        if isinstance(node, dict):
            for key, value in node.items():
                if key != 'variables':
                    walk(value, path + '.' + key if path else key, where)
        elif isinstance(node, (int, float)) and not isinstance(node, bool):
            numbers.add(path)
        elif isinstance(node, str) and re.fullmatch(r'-?\d+(\.\d+)?', node):
            texts[path].append(where)

    for v in index['vendors']:
        for group in ('filaments', 'prints', 'resins', 'resin_prints'):
            for rel in v[group]:
                walk(load(pack, rel)['profile']['settings'], '', rel)
        for m in v['models']:
            doc = load(pack, m['file'])
            walk(doc['common']['settings'], '', m['file'])
            for var in doc['variants']:
                walk(var['settings'], '', '%s#%s' % (m['file'], var['id']))
    counts['settings written as numbers'] = len(numbers)
    for path in sorted(numbers & set(texts)):
        problems['setting written as text where it is a number: ' + path].extend(texts[path])


def check_default_materials(pack, index, problems, counts, notes):
    """A default filament that nothing declares is never a hot material picked at random.

    pack, index              the pack's folder and index.json.
    problems, counts, notes  problems receives the printers whose source names no filament and that open with one
                             that is neither a PLA nor one of the materials their model lists; notes, the printers
                             that open with another type of filament than the one their source names (to look at).

    22 printers opened with "AliZ PA-CF" at 290 C, the first of the alphabet, where the program uses Generic PLA."""
    types, cache = ('PLA', 'PETG', 'PCTG', 'PET', 'ABS', 'ASA', 'TPU', 'FLEX', 'PA', 'PC'), {}

    def kind_of(text):
        upper = (text or '').upper()
        return next((k for k in types if re.search(r'(?<![A-Z])%s(?![A-Z])' % k, upper)), None)

    for v in index['vendors']:
        for m in v['models']:
            if m['technology'] != 'fff':
                continue
            listed = {n.split(' @')[0] for n in m.get('default_materials', [])}
            for var in load(pack, m['file'])['variants']:
                chosen = var['defaults'].get('filament') or []
                if not chosen:
                    continue
                if chosen[0] not in cache:
                    e = load(pack, chosen[0])
                    cache[chosen[0]] = (e['profile']['name'], (e.get('material') or {}).get('type'))
                name, material = cache[chosen[0]]
                got = kind_of(material)
                where = '%s#%s' % (m['file'], var['id'])
                named = [n for n in (var.get('source_defaults') or {}).get('filament', []) if n]
                if not named:
                    counts['default filaments that the source does not name'] += 1
                    if got != 'PLA' and name.split(' @')[0] not in listed:
                        problems['default filament that nothing declares and is not PLA'].append(
                            '%s: %s (%s)' % (where, name, material))
                elif kind_of(named[0]) and got and kind_of(named[0]) != got:
                    notes['default filament of another type than the named one'].append(
                        '%s: %s, named %s' % (where, name, named[0]))


def check_default_prints(pack, index, sets, problems, counts):
    """A printer whose default print is not the one its source names has the closest one: no other print of its
    bundle that fits it has the named one's product name (before " @"), or else its layer height, when the default
    has neither (the order in which PrusaSlicer and OrcaSlicer look for a print).

    pack, index, sets  the pack's folder, index.json and compatible sets (lists of printer numbers).
    problems, counts   receive the printers that open with a farther print, and how many were compared.

    The height of the named print is read from its name ("0.20mm Standard"), since it may not be in the pack."""
    number = {p: i for i, p in enumerate(index['printers'])}
    members = [set(s) for s in sets]
    for v in index['vendors']:
        prints = {}
        for rel in v['prints']:
            e = load(pack, rel)
            height = str(e['original'].get('layer_height', '')).split(',')[0]
            prints[rel] = (e['profile']['name'], float(height) if re.fullmatch(r'[\d.]+', height) else None,
                           e['compatible'])
        for m in v['models']:
            if m['technology'] != 'fff':
                continue
            for var in load(pack, m['file'])['variants']:
                wanted = (var.get('source_defaults') or {}).get('print') or ''
                chosen = (var['defaults'].get('print') or [None])[0]
                stated = re.match(r'(\d*\.\d+) ?mm', wanted)
                if not stated or chosen not in prints or prints[chosen][0] == wanted:
                    continue
                counts['default prints compared with the named one'] += 1
                where = '%s#%s' % (m['file'], var['id'])

                def rank(print_entry):
                    name, height, _ = print_entry
                    if name.split(' @')[0] == wanted.strip('*').split(' @')[0]:
                        return 0
                    return 1 if height is not None and abs(height - float(stated.group(1))) < 0.0005 else 2

                fitting = [p for p in prints.values() if p[2] is not None and number.get(where) in members[p[2]]]
                if fitting and rank(prints[chosen]) > min(rank(p) for p in fitting):
                    problems['default print farther from the named one than another that fits'].append(
                        '%s: %s, named %s' % (where, prints[chosen][0], wanted))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pack')
    ap.add_argument('--report')
    ap.add_argument('--community', help='the community data folder: each printer file must name a pack model')
    args = ap.parse_args()

    index = load(args.pack, 'index.json')
    sets = load(args.pack, 'compatible.json')['sets']
    problems = collections.defaultdict(list)
    notes = collections.defaultdict(list)
    counts = collections.Counter()

    for i, s in enumerate(sets):
        if not s:
            problems['empty compatible set'].append('set %d' % i)
        bad = [p for p in s if not 0 <= p < len(index['printers'])]
        if bad:
            problems['compatible set with unknown printers'].append('set %d: %s' % (i, bad))

    for v in index['vendors']:
        for group in ('filaments', 'prints', 'resins', 'resin_prints'):
            for rel in v[group]:
                e = load(args.pack, rel)
                settings = json.loads(json.dumps(e['profile']['settings']))
                for path in e.get('from_source_program', []) + e.get('from_program_default', []):  # filled from the source program, not translated
                    parts = path.split('.')
                    node = settings
                    for part in parts[:-1]:
                        node = node.get(part, {})
                    node.pop(parts[-1], None)
                prune(settings)
                if group == 'filaments':
                    # The material block says what the settings say (type, density, cost).
                    ext = e['profile']['settings'].get('extrusion') or {}
                    mat = e.get('material') or {}
                    for mk, sk in (('type', 'type'), ('density', 'density'), ('cost_per_kg', 'cost')):
                        if mat.get(mk) not in (None, '') and ext.get(sk) is not None and mat[mk] != ext[sk]:
                            problems['filament material block not as its settings'].append(
                                '%s: material.%s %s, extrusion.%s %s' % (rel, mk, mat[mk], sk, ext[sk]))
                # The source program's values over the bundle's (source_over_bundle) are part of the profile.
                given = dict(e['original'], **{k: v['source'] for k, v in (e.get('source_over_bundle') or {}).items()})
                same_translation(KINDS[group], given, settings, rel, problems, counts, nozzle=e.get('nozzle'))
                sv = (e.get('source_values') or {}).get('dialect')
                g = e.get('gcode') or {}
                if group == 'filaments' and sv in SOURCE_PROGRAMS and \
                        any(isinstance(t, str) and t.strip() for t in (g.get('templates') or {}).values()) and \
                        g.get('origin') != 'source_program':
                    problems['filament G-code from the converted bundle while its source program is read'].append(rel)
                for path in quoted_texts({'settings': e['profile']['settings'], 'material': e.get('material')}):
                    problems['text written with the quotes of the bundle file: ' + path].append(rel)
                counts[group] += 1
                c = e.get('compatible')
                if c is not None and not (isinstance(c, int) and 0 <= c < len(sets)):
                    problems['entry pointing to a missing compatible set'].append(rel)
                elif c is not None and not sets[c]:
                    problems['entry with an empty compatible set'].append(rel)
                if group == 'prints' and e.get('nozzle') is None:
                    said = nozzle_said(e)
                    if said is not None:
                        problems['print without nozzle, and its name or condition gives %s' % said].append(rel)
                    else:
                        counts['prints for any nozzle'] += 1

    # Start G-code of every printer model variant.
    by_text = collections.defaultdict(list)
    for v in index['vendors']:
        for m in v['models']:
            doc = load(args.pack, m['file'])
            for key, rel in (doc.get('assets') or {}).items():
                if not os.path.isfile(os.path.join(args.pack, rel)):
                    problems['model picture or bed that is not in the pack'].append('%s: %s' % (m['file'], key))
            bed_file = (doc.get('assets') or {}).get('bed_model')
            if bed_file and 'assets.bed_model' in (doc.get('from_source_program') or []) and \
                    os.path.isfile(os.path.join(args.pack, bed_file)) and \
                    (doc['common'].get('gcode') or {}).get('dialect') == 'cura':
                # A bed converted from UltiMaker Cura's platform: its plate at Z 0, under the printer's bed.
                counts['beds converted from Cura'] += 1
                bed = merged_block(doc['common']['settings'], doc['variants'][0]['settings']).get('machine', {}).get(
                    'bed')
                with open(os.path.join(args.pack, bed_file), 'rb') as f:
                    tris = cura_platform.read_binary_stl(f.read())
                if not bed or cura_platform.plate_coverage(tris, bed) < 0.5:
                    problems['bed converted from Cura without its plate at Z 0 under the bed'].append(m['file'])
            if doc.get('assets') != m.get('assets'):
                problems['model whose index entry and file give other pictures'].append(m['file'])
            for var in doc['variants']:
                original = dict(doc.get('original_common', {}), **var.get('original', {}))
                settings = merged_block(doc['common']['settings'], var['settings'])
                settings = json.loads(json.dumps(settings))
                # Filled from the source program, or its default where nothing states the option (the firmware):
                # not a translation of the variant's own values.
                for path in var.get('from_source_program', []) + var.get('from_program_default', []):
                    group, _, key = path.partition('.')
                    settings.get(group, {}).pop(key, None)
                for path in quoted_texts(settings):
                    problems['text written with the quotes of the bundle file: ' + path].append(
                        '%s#%s' % (m['file'], var['id']))
                prune(settings)
                same_translation('printer' if m['technology'] == 'fff' else 'printer_sla', original, settings,
                                 '%s#%s' % (m['file'], var['id']), problems, counts)
                if m['technology'] == 'fff' and not (settings.get('machine') or {}).get('nozzle_diameter') and \
                        not any(p == 'machine.nozzle_diameter' for p in var.get('from_source_program', [])):
                    problems['FFF printer without a nozzle'].append('%s#%s' % (m['file'], var['id']))
            if m['technology'] != 'fff':
                continue
            for var in doc['variants']:
                counts['fff variants'] += 1
                g = merged_block(doc['common'].get('gcode'), var.get('gcode'))
                where = '%s#%s' % (m['file'], var['id'])
                if g and g.get('origin') == 'source_program' and g.get('dialect') != 'cura':
                    original = dict(doc.get('original_common', {}), **var.get('original', {}))
                    preset = {k: v for k, v in (g.get('values') or {}).items()
                              if k not in (g.get('program_defaults') or ())}  # not the program's own defaults
                    lost = lost_values(original, preset)
                    if lost:
                        full, _ = translation.translate('printer', dict(original, **lost),
                                                        rules={'gcode_template': lambda e, c, s: (True, ())})
                        have = merged_block(doc['common']['settings'], var['settings'])
                        for group, items in full.items():
                            for key, value in (items.items() if isinstance(items, dict) else ()):
                                if key not in (have.get(group) or {}):
                                    problems['printer without a value that its source program gives: %s.%s'
                                             % (group, key)].append(where)
                if not g:
                    problems['printer without a G-code block'].append(where)
                    continue
                if g.get('dialect') not in DIALECTS:
                    problems['G-code block with an unknown dialect'].append('%s: %s' % (where, g.get('dialect')))
                for k, t in (g.get('templates') or {}).items():
                    if not (isinstance(t, str) or (isinstance(t, list) and all(x is None or isinstance(x, str)
                                                                                for x in t))):
                        problems['G-code template that is not text'].append('%s: %s' % (where, k))
                if not merged_block(doc['common']['settings'], var['settings']).get('machine', {}).get('bed'):
                    # The G-code's print_bed_max / bed variables need it (CR-20, QA 2026-11-17).
                    problems['FFF printer without a bed'].append(where)
                for k in ('start', 'end'):
                    t = ((g.get('templates') or {}).get(k) or '').strip()
                    if CURA_EXPRESSION_TEXT.match(t):
                        # Z-Bolt Classic in Cura 5bea2f8: the printer would get lines starting with a quote.
                        problems['%s G-code that is a Cura expression, not G-code' % k].append(where)
                    elif '\n' not in t and len(COMMAND.findall(t.partition(';')[2])) >= 3:
                        # Vertex Nano K8600 in Cura: every command after the ';' of a single line, so none runs.
                        problems['%s G-code on one commented line' % k].append(where)
                if not merged_block(doc['common']['settings'], var['settings']).get('machine', {}).get('flavor'):
                    # Without it the engine's own default firmware decides the commands (M3D Enabler, 2026-12-14).
                    problems['FFF printer without a firmware (machine.flavor)'].append(where)
                start = (g.get('templates') or {}).get('start')
                if start and start.strip():
                    counts['fff variants with a start G-code'] += 1
                    by_text[start].append((doc['model']['name'], where, g))
                else:
                    # Without it the printer neither homes nor heats nor purges (QA, 2026-11-17).
                    problems['FFF printer without a start G-code'].append(where)
                end = (g.get('templates') or {}).get('end')
                if not (end and end.strip()):
                    problems['FFF printer without an end G-code'].append(where)
    for text, users in by_text.items():
        models = sorted({u[0] for u in users})
        if len(models) < 2:
            continue
        counts['start G-codes shared by several models'] += 1
        fell_back = [w for name, w, g in users if g.get('origin') == 'converted_bundle' and
                     g.get('source', {}).get('program') in SOURCE_PROGRAMS]
        from_root = [w for name, w, g in users if VENDOR_ROOT.search(str((g.get('from') or {}).get('start', '')))]
        names = '%d models (%s)' % (len(models), ', '.join(models[:6]) + (', …' if len(models) > 6 else ''))
        if fell_back:
            problems['start G-code shared by different models by accident'].append(
                names + ': from the converted bundle instead of the source program')
        elif from_root:
            # As the source program has it (these models have no start G-code of their own there): not an error.
            notes['start G-code of the vendor-wide base, as in the source program'].append(names)

    listed = {r for v in index['vendors'] for r in v['printers']}
    for ref in index['printers']:
        if ref not in listed:
            problems['printer variant that no vendor lists'].append(ref)
    check_defaults(args.pack, index, sets, problems, counts, notes)
    check_print_nozzles(args.pack, index, sets, problems, counts)
    if args.community:
        models = {(v['id'], m['id']) for v in index['vendors'] for m in v['models']}
        for root, _, files in os.walk(os.path.join(args.community, 'printers')):
            for f in sorted(files):
                if not f.endswith('.json'):
                    continue
                path = os.path.join(root, f)
                pm = (json.load(open(path, encoding='utf-8')).get('pack_model') or {})
                counts['community printers'] += 1
                if (pm.get('bundle'), pm.get('id')) not in models:
                    problems['community printer without a pack model of the pack'].append(path)
        check_community_filaments(args.pack, args.community, problems, counts, notes)
    check_published_printers(index, problems, counts)
    check_number_types(args.pack, index, problems, counts)
    check_default_materials(args.pack, index, problems, counts, notes)
    check_default_prints(args.pack, index, sets, problems, counts)
    check_tables(args.pack, index, problems, counts)
    report = {'counts': dict(counts), 'problems': dict(problems), 'notes': dict(notes)}
    if args.report:
        with open(args.report, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(dict(counts)))
    for k, items in sorted(problems.items()):
        print('%d %s' % (len(items), k))
        for x in items[:10]:
            print('   ', x)
    for k, items in sorted(notes.items()):
        print('note: %d %s' % (len(items), k))
        for x in items[:10]:
            print('   ', x)
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
