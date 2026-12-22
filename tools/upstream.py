"""Reads the original printer profiles of the programs that Tisma Slicer converted its bundles from (OrcaSlicer,
Creality Print, Elegoo Slicer: JSON presets; UltiMaker Cura: definition files), to take each printer's own custom
G-code as written there, macros included.

Tisma Slicer's bundles name their source in their first lines ("converted from <program> (<repository>, <folder>)" and
"from commit <sha>"). Its converter renamed the source's variables to PrusaSlicer's and, for OrcaSlicer, did not
follow "include" (the per-model G-code templates of the Bambu Lab printers), so the pack takes the G-code from the
source itself, with the source's own variable names (its "dialect"; docs/FORMAT.md, "G-code de la máquina").
"""

import ast
import glob
import json
import os
import re

HEADER = re.compile(r'converted from ([^(]+?) \((https://github\.com/[^,\s]+), ([^)]+)\)')
COMMIT = re.compile(r'from commit ([0-9a-f]{40})')

DIALECTS = {'https://github.com/SoftFever/OrcaSlicer': 'orcaslicer',
            'https://github.com/CrealityOfficial/CrealityPrint': 'crealityprint',
            'https://github.com/ELEGOO-3D/ElegooSlicer': 'elegooslicer',
            'https://github.com/Ultimaker/Cura': 'cura',
            # A fork of OrcaSlicer for belt printers, with OrcaSlicer's option names (its IdeaFormer IR3 V2 preset).
            'https://github.com/kdho77/VertexSlice': 'orcaslicer',
            # Bambu Lab's own slicer, the one OrcaSlicer was forked from: OrcaSlicer's option names in its profiles.
            'https://github.com/bambulab/BambuStudio': 'orcaslicer',
            # QIDI's own slicer, from Bambu Studio and OrcaSlicer.
            'https://github.com/QIDITech/QIDIStudio': 'orcaslicer',
            # Flashforge's own OrcaSlicer.
            'https://github.com/FlashForge/Orca-Flashforge': 'orcaslicer',
            # Anycubic's own OrcaSlicer.
            'https://github.com/ANYCUBIC-3D/AnycubicSlicerNext': 'orcaslicer',
            # Snapmaker's own OrcaSlicer (Snapmaker Orca).
            'https://github.com/Snapmaker/OrcaSlicer': 'orcaslicer'}

# The custom G-code keys of each dialect and the pack's name for each (docs/FORMAT.md). Keys of a dialect that end in
# "_gcode" and are not here are kept with their own name.
PRUSA_KEYS = {'start_gcode': 'start', 'end_gcode': 'end', 'before_layer_gcode': 'before_layer_change',
              'layer_gcode': 'layer_change', 'toolchange_gcode': 'toolchange', 'between_objects_gcode':
              'between_objects', 'color_change_gcode': 'color_change', 'pause_print_gcode': 'pause',
              'template_custom_gcode': 'custom', 'start_filament_gcode': 'filament_start',
              'end_filament_gcode': 'filament_end'}
ORCA_KEYS = {'machine_start_gcode': 'start', 'machine_end_gcode': 'end', 'before_layer_change_gcode':
             'before_layer_change', 'layer_change_gcode': 'layer_change', 'change_filament_gcode': 'toolchange',
             'printing_by_object_gcode': 'between_objects', 'machine_pause_gcode': 'pause',
             'template_custom_gcode': 'custom', 'time_lapse_gcode': 'timelapse', 'change_extrusion_role_gcode':
             'extrusion_role_change', 'filament_start_gcode': 'filament_start', 'filament_end_gcode': 'filament_end'}
CURA_KEYS = {'machine_start_gcode': 'start', 'machine_end_gcode': 'end'}
CURA_EXTRUDER_KEYS = {'machine_extruder_start_code': 'extruder_start', 'machine_extruder_end_code': 'extruder_end'}
NON_GCODE = {'machine_start_gcode', 'machine_end_gcode'}  # Cura keys that are G-code without the suffix rule
# Options of the OrcaSlicer family whose name ends in "_gcode" but are yes/no, not G-code (PrintConfig.cpp: coBool;
# belt_inclined_gcode is VertexSlice's, 1d6ad28). They are machine values, never templates.
NOT_TEXT = {'emit_machine_limits_to_gcode', 'export_gcode', 'belt_inclined_gcode'}

# ORCA_PRINTER_GCODE_OPTIONS
#   What: every G-code option of a printer preset in the OrcaSlicer family: the single-text ("coString") options
#         whose name ends in "_gcode" in s_Preset_printer_options (Preset.cpp) of OrcaSlicer 1d577ea, Creality Print
#         59ae8cb, Elegoo Slicer 2d507e3, Bambu Studio 930fe93, QIDI Studio 21d4745, Anycubic Slicer Next 6103ed8,
#         Orca-Flashforge c45cc82 and Snapmaker Orca 9921461 (their union).
#   Why:  a key of a preset file that is not an option of the program is dropped when the program loads the file
#         (PrintConfigDef::handle_legacy empties an unknown key; Preset::remove_invalid_keys), so its text is never
#         printed. The pack must not carry it as a template: OrcaSlicer's Raise3D Pro3 writes its tool change under
#         "toolchange_gcode" (PrusaSlicer's name) next to an empty "change_filament_gcode", and its WonderMaker ZR
#         Ultra a "filament_swap_gcode"; VertexSlice's IdeaFormer IR3 V2 a yes/no "belt_inclined_gcode".
#   Overdoing it: a new G-code option of a later version of a program must be added here, or the pack leaves it
#         out; tools/check_gcode_sources.py reads the programs' own lists and fails on it.
ORCA_PRINTER_GCODE_OPTIONS = {
    'file_start_gcode', 'machine_start_gcode', 'machine_end_gcode', 'before_layer_change_gcode',
    'printing_by_object_gcode', 'layer_change_gcode', 'time_lapse_gcode', 'wrapping_detection_gcode',
    'change_filament_gcode', 'change_extrusion_role_gcode', 'machine_pause_gcode', 'template_custom_gcode'}

# ORCA_LEGACY_GCODE_KEYS
#   Old names of G-code options that the family's programs still read (PrintConfigDef::handle_legacy in every
#   PrintConfig.cpp listed above): old name -> the option it is read as.
ORCA_LEGACY_GCODE_KEYS = {'tool_change_gcode': 'change_filament_gcode'}


def bundle_source(path):
    """(program, repository, folder, commit) of a Tisma Slicer bundle, from its first lines, or None."""
    with open(path, encoding='utf-8') as f:
        head = ' '.join(line.lstrip('#').strip() for line in f.read(1200).splitlines() if line.startswith('#'))
    m, c = HEADER.search(head), COMMIT.search(head)
    if not m:
        return None
    return m.group(1).strip(), m.group(2).rstrip('/'), m.group(3).strip(), c.group(1) if c else ''


class OrcaVendor:
    """The presets of one kind ("machine", "process" or "filament") of an OrcaSlicer-style vendor folder
    (resources/profiles/<vendor>), by name. Parents not in the folder are looked for in the fallback folders (the
    shared OrcaFilamentLibrary for filaments)."""

    def __init__(self, folder, fallback_folders=(), kind='machine'):
        self.folder = folder
        self.presets = {}   # every preset by name: the vendor's own first, then the fallback folders'
        self.by_root = []   # the same, one dictionary per folder (the vendor's, then each fallback)
        self.root_of = {}   # preset name -> the place in by_root of the folder self.presets took it from
        for place, root in enumerate((folder,) + tuple(fallback_folders)):
            own = {}
            for f in sorted(glob.glob(os.path.join(root, kind, '**', '*.json'), recursive=True)):
                try:
                    d = json.load(open(f, encoding='utf-8'))
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(d, dict) and d.get('name'):
                    own.setdefault(d['name'], (os.path.relpath(f, os.path.dirname(folder)), d))
            self.by_root.append(own)
            for name, entry in own.items():
                if name not in self.presets:
                    self.presets[name] = entry
                    self.root_of[name] = place

    def find(self, name):
        """The preset of a Tisma Slicer name. Tisma Slicer adds ' @Orca <vendor>' when a name clashes."""
        if name in self.presets:
            return name
        short = re.sub(r' @(Orca|CrealityPrint|ElegooSlicer)\b.*$', '', name)
        return short if short in self.presets else None

    def resolve(self, name, depth=0, root=None):
        """(values, {key: file that set it}) with "inherits" and "include" followed: the parent first, then the
        included templates in order, then the preset's own values.

        root -- None for a preset of the vendor: its parents are looked for among the vendor's own presets first and
                then in the fallback folders, as the program does (the presets it installed for the vendor, then the
                shared library's). A number (a place in by_root) for a preset of a fallback folder: its parents are
                looked for in that folder only. The program resolves the shared filament library whole before any
                vendor, so a library preset never takes a parent from a vendor: OrcaSlicer's FLSun has its own
                "fdm_filament_pla", another one than the library's that "Generic PLA High Speed @System" inherits."""
        known = self.presets if root is None else self.by_root[root]
        path, d = known[name]
        inner = (self.root_of[name] or None) if root is None else root  # where this preset's own parents live
        values, where = {}, {}
        parent = d.get('inherits')
        if parent and depth < 30:
            if parent not in (self.presets if inner is None else self.by_root[inner]):
                raise KeyError('parent "%s" of "%s" not found' % (parent, name))
            values, where = self.resolve(parent, depth + 1, inner)
        includes = d.get('include') or []
        if isinstance(includes, str):
            includes = [includes]
        known = self.presets if inner is None else self.by_root[inner]
        for inc in includes:
            if inc not in known:
                raise KeyError('include "%s" of "%s" not found' % (inc, name))
            ipath, idoc = known[inc]
            for k, v in idoc.items():
                if k not in ('name', 'type', 'instantiation', 'inherits', 'from', 'setting_id', 'include'):
                    values[k] = v
                    where[k] = ipath
        for k, v in d.items():
            if k in ('inherits', 'include'):
                continue
            values[k] = v
            where[k] = path
        return values, where


class CuraDefinitions:
    """UltiMaker Cura machine definitions (resources/definitions) and their extruders (resources/extruders)."""

    def __init__(self, resources):
        self.resources = resources
        self.defs = {}
        for kind in ('definitions', 'extruders'):
            for f in glob.glob(os.path.join(resources, kind, '*.def.json')):
                try:
                    d = json.load(open(f, encoding='utf-8'))
                except (ValueError, UnicodeDecodeError):
                    continue
                # The label of the file, with "/" on every system: CURA_TEXT_AS_EXPRESSION names files this way, and
                # with os.path.join a pack built on Windows lost the owner's decision for the Z-Bolt Classic.
                self.defs[os.path.basename(f)[:-len('.def.json')]] = (kind + '/' + os.path.basename(f), d)

    def properties(self, def_id, depth=0):
        """The "default_value" and "value" properties that the overrides of a definition and of its parents state,
        merged as Cura does: ({key: {property: what the file says}}, {key: file that last touched it}, metadata).

        Cura (Uranium, UM/Settings/DefinitionContainer.py: _resolveInheritance, _mergeDicts) merges the files of the
        "inherits" chain key by key and property by property, the child over the parent. So a child that states
        only "default_value" does not take away a "value" its parent stated, and the reverse."""
        path, d = self.defs[def_id]
        props, where, meta = {}, {}, {}
        if d.get('inherits') and depth < 30:
            props, where, meta = self.properties(d['inherits'], depth + 1)
            props = {k: dict(v) for k, v in props.items()}
        meta = dict(meta, **d.get('metadata', {}))
        for k, o in (d.get('overrides') or {}).items():
            if not isinstance(o, dict):
                continue
            own = {}
            # "default value" (with a space) is not a property of Cura, which ignores it and keeps the parent's
            # G-code; the two definitions that write it (seckit_skgo, seckit_sktank, their end G-code) mean
            # "default_value", and the pack takes their text (docs/FORMAT.md).
            if 'default_value' in o or 'default value' in o:
                own['default_value'] = o.get('default_value', o.get('default value'))
            if 'value' in o:
                own['value'] = o['value']
            if own:
                props.setdefault(k, {}).update(own)
                where[k] = path
        return props, where, meta

    def resolve(self, def_id, depth=0):
        """({key: (fixed value or None, value expression or None)}, {key: file}, metadata) of a definition.

        The value of a setting, as Cura takes it (DefinitionContainer.getProperty): its "value" when one is stated
        anywhere in the chain, else its "default_value". A "value" is a Python expression when it is a text, and a
        fixed value when it is not (relative_extrusion: {"value": true}); an expression that is only a number or
        yes/no ("False", "300") is that fixed value too. A text expression stays an expression (the G-code that
        cura_text_expression evaluates). Settings that only fdmprinter.def.json declares give their default_value."""
        props, where, meta = self.properties(def_id)
        values = {}
        for k, p in props.items():
            if 'value' in p and isinstance(p['value'], str):
                try:
                    literal = ast.literal_eval(p['value'].strip())
                except (ValueError, SyntaxError):
                    literal = None
                values[k] = (literal, None) if isinstance(literal, (bool, int, float)) else (None, p['value'])
            elif 'value' in p:
                values[k] = (p['value'], None)
            elif p.get('default_value') is not None:
                values[k] = (p['default_value'], None)
        # fdmprinter.def.json declares the settings in "settings" with their default values.
        chain, cur = [], def_id
        while cur in self.defs and len(chain) < 30:
            chain.append(cur)
            cur = self.defs[cur][1].get('inherits')
        for cur in reversed(chain):
            path, d = self.defs[cur]
            for k, dv in _setting_defaults(d.get('settings') or {}):
                if k not in values:
                    values[k] = (dv, None)
                    where.setdefault(k, path)
        return values, where, meta

    def effective(self, def_id, key, depth=0):
        """The value Cura gives a setting of a definition, or None when it cannot be worked out here.

        As resolve(), and with the "value" that fdmprinter.def.json itself declares for the setting, which holds
        for every printer that does not state another one: relative_extrusion is declared there as
        machine_gcode_flavor=="RepRap (RepRap)", so every RepRapFirmware printer of Cura extrudes in relative.
        A "value" text is evaluated when it only compares, joins or chooses between fixed values and other settings
        of the same definition (==, !=, and, or, not, +, a if test else b)."""
        if def_id not in self.defs or depth > 8:
            return None
        declared, cur, hops = {}, def_id, 0
        while cur in self.defs and hops < 30:
            found = _find_setting(self.defs[cur][1].get('settings') or {}, key)
            if found is not None:
                declared = found
                break
            cur, hops = self.defs[cur][1].get('inherits'), hops + 1
        props = {p: declared[p] for p in ('default_value', 'value') if p in declared}
        props.update(self.properties(def_id)[0].get(key, {}))
        if 'value' not in props:
            return props.get('default_value')
        if not isinstance(props['value'], str):
            return props['value']

        def ev(n):
            if isinstance(n, ast.Constant) and isinstance(n.value, (str, bool, int, float)):
                return n.value
            if isinstance(n, ast.Name):
                value = self.effective(def_id, n.id, depth + 1)
                if value is None:
                    raise ValueError(n.id)
                return value
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                return ev(n.left) + ev(n.right)
            if isinstance(n, ast.IfExp):
                return ev(n.body) if ev(n.test) else ev(n.orelse)
            if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.Eq, ast.NotEq)):
                same = ev(n.left) == ev(n.comparators[0])
                return same if isinstance(n.ops[0], ast.Eq) else not same
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
                return not ev(n.operand)
            if isinstance(n, ast.BoolOp):
                results = [ev(v) for v in n.values]
                return all(results) if isinstance(n.op, ast.And) else any(results)
            raise ValueError(type(n).__name__)

        try:
            return ev(ast.parse(props['value'].strip(), mode='eval').body)
        except (ValueError, SyntaxError, TypeError):
            return None


def _find_setting(tree, key):
    """The declaration of a setting ({property: value}) in a definition's "settings" tree, or None."""
    for k, s in tree.items():
        if not isinstance(s, dict):
            continue
        if k == key:
            return s
        found = _find_setting(s.get('children') or {}, key)
        if found is not None:
            return found
    return None


def _setting_defaults(tree):
    for k, s in tree.items():
        if not isinstance(s, dict):
            continue
        if 'default_value' in s and s.get('type') != 'category':
            yield k, s['default_value']
        yield from _setting_defaults(s.get('children') or {})


def orca_compatible(vendor, name):
    """(compatible_printers list, compatible_printers_condition) of a process or filament preset as the source
    program resolves it (inherited from its parents like every other value), or None if the preset is unknown."""
    key = vendor.find(name)
    if key is None:
        return None
    values, _ = vendor.resolve(key)
    printers = values.get('compatible_printers') or []
    if isinstance(printers, str):
        printers = [x.strip().strip('"') for x in printers.split(';') if x.strip()]
    return key, list(printers), str(values.get('compatible_printers_condition') or '')


IDENTITY_KEYS = {'name', 'type', 'inherits', 'include', 'from', 'setting_id', 'instantiation', 'description',
                 'renamed_from', 'compatible_printers', 'compatible_printers_condition', 'print_settings_id',
                 'filament_settings_id', 'filament_id', 'version', 'is_custom_defined'}


def merged_groups(vendor, converted=None):
    """The instantiated presets of a vendor folder in the groups Tisma Slicer's converter merges into one: the same
    base name (before " @") and the same values (OrcaSlicer repeats a process for every printer of a family). It
    keeps one preset of a group, for the printers of all of them. converted(values, printers): the values as that
    converter writes them, which it compares (two presets that differ only in values it drops are one); the source
    values themselves when not given. [([names], [printers of all])], in name order."""
    groups = {}
    for name in sorted(vendor.presets):
        path, d = vendor.presets[name]
        if str(d.get('instantiation', '')).lower() != 'true' or path.split(os.sep)[0] != os.path.basename(
                vendor.folder):
            continue
        try:
            values = vendor.resolve(name)[0]
        except KeyError:
            continue
        printers = values.get('compatible_printers') or []
        if isinstance(printers, str):
            printers = [x.strip().strip('"') for x in printers.split(';') if x.strip()]
        if not printers:
            continue
        same = converted(values, printers) if converted else \
            {k: v for k, v in values.items() if k not in IDENTITY_KEYS}
        key = (name.split(' @')[0].strip(), json.dumps(same, sort_keys=True))
        groups.setdefault(key, []).append((name, list(printers)))
    out = []
    for members in groups.values():
        union = []
        for _, printers in members:
            union += [p for p in printers if p not in union]
        out.append(([n for n, _ in members], union))
    return out


def merged_compatible(vendor, converted=None):
    """{preset name: the printers of its whole merge group (merged_groups)}."""
    return {n: union for names, union in merged_groups(vendor, converted) for n in names}


def _gcode_keys(values, table, options=None):
    """The G-code texts among a preset's values: {pack name: (source key, text)}.

    values  -- the resolved values of a preset ({key: value})
    table   -- the dialect's {source key: pack name} (ORCA_KEYS); a G-code key not in it keeps its own name
    options -- the G-code options the program has for this kind of preset (ORCA_PRINTER_GCODE_OPTIONS), or None to
               take every key that ends in "_gcode"; with it, a key the program does not have is left out, and an
               old name (ORCA_LEGACY_GCODE_KEYS) is read as its option unless the preset states the option too"""
    out = {}
    if options is not None:
        renamed = {}
        for k, v in values.items():
            new = ORCA_LEGACY_GCODE_KEYS.get(k, k)
            if new in options and (new == k or new not in values):
                renamed[new] = v
        values = renamed
    for k, v in values.items():
        if k in NOT_TEXT:
            continue
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            # A single-text option written as a JSON list (OrcaSlicer's Prusa CORE One, SeeMeCNC, TwoTrees SK1, BLOCKS
            # RF50): the program joins the elements with a comma before reading the text (ConfigBase::load_from_json,
            # parse_str_arr with single_sep ',' for a coString).
            v = ','.join(v)
        if not isinstance(v, str):
            continue
        if k in table:
            out[table[k]] = (k, v)
        elif k.endswith('_gcode') and k not in NON_GCODE:
            out[k] = (k, v)
    return out


def unescape_cstyle(text):
    """The text as the OrcaSlicer family reads a single-text option from its JSON presets (ConfigBase::load_from_json
    -> set_deserialize -> unescape_string_cstyle, OrcaSlicer and Snapmaker Orca Config.cpp): "\\r" and "\\n" become
    the characters, a backslash before any other character is dropped, a lone backslash at the end ends the text
    there (the program refuses it: its value is not set; here the text up to it). Lists (the filament G-code) go
    through the same path escaped first, so they are read as they are."""
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '\\':
            i += 1
            if i == len(text):
                break
            c = {'r': '\r', 'n': '\n'}.get(text[i], text[i])
        out.append(c)
        i += 1
    return ''.join(out)


def orca_machine_gcode(vendor, name):
    """The G-code block (docs/FORMAT.md) of an OrcaSlicer-style printer preset, or None if the preset is unknown."""
    key = vendor.find(name)
    if key is None:
        return None
    values, where = vendor.resolve(key)
    templates, keys, origin = {}, {}, {}
    for neutral, (k, v) in sorted(_gcode_keys(values, ORCA_KEYS, ORCA_PRINTER_GCODE_OPTIONS).items()):
        templates[neutral] = unescape_cstyle(v) if isinstance(v, str) else v
        keys[neutral] = k
        # An option read from its old name (ORCA_LEGACY_GCODE_KEYS) comes from the file that writes the old name.
        origin[neutral] = where.get(k) or next(where[old] for old, new in ORCA_LEGACY_GCODE_KEYS.items()
                                               if new == k and old in where)
    rel = values.get('use_relative_e_distances')
    # The machine's values for the variables of the macros: everything but the G-code itself (a text or, in a few
    # presets, a list of texts) and the file's own labels. A yes/no whose name ends in "_gcode" (NOT_TEXT) is a value.
    return {'preset': key, 'templates': templates, 'keys': keys, 'from': origin,
            'relative_extrusion': None if rel is None else str(rel).strip() in ('1', 'true'),
            'values': {k: v for k, v in values.items()
                       if not (k.endswith('_gcode') and k not in NOT_TEXT and isinstance(v, (str, list)))
                       and k not in ('name', 'type', 'instantiation', 'from', 'setting_id')}}


def cura_text_expression(ex, values):
    """The text a Cura value expression gives, or None. Only text, "+", "a if test else b" and "==" / "!=" are read,
    with names that the definition sets to a fixed value (default_value, not an expression of their own); Cura
    evaluates these with the machine's settings (fusedform_base: "'M104 S0' + ('\\nM140 S0' if machine_heated_bed
    else '') + ..."). Anything else is left out."""
    try:
        tree = ast.parse(ex, mode='eval')
    except (SyntaxError, ValueError):
        return None

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (str, bool, int, float)):
            return n.value
        if isinstance(n, ast.Name):
            dv, nex = values.get(n.id, (None, None))
            if nex is not None or dv is None:
                raise ValueError(n.id)
            return dv
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            a, b = ev(n.left), ev(n.right)
            if not (isinstance(a, str) and isinstance(b, str)):
                raise ValueError('+')
            return a + b
        if isinstance(n, ast.IfExp):
            return ev(n.body) if ev(n.test) else ev(n.orelse)
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.Eq, ast.NotEq)):
            same = ev(n.left) == ev(n.comparators[0])
            return same if isinstance(n.ops[0], ast.Eq) else not same
        raise ValueError(type(n).__name__)

    try:
        out = ev(tree.body)
    except ValueError:
        return None
    return out if isinstance(out, str) else None


# Cura G-code written as a value expression but stored as default_value, which Cura sends as literal text (the
# printer gets lines that start with a quote and the heaters stay on). Read as the expression it was, with its line
# breaks back as "\\n" (owner's decision; the block's "decision"). (definition file, key) -> decision.
CURA_TEXT_AS_EXPRESSION = {
    ('definitions/z-bolt_classic.def.json', 'machine_end_gcode'): (
        "owner, 2026-11-17: Cura 22f7d30 moved this expression from value to default_value, so Cura sends it as "
        "text; evaluated as the value it was when the printer was added (c270b94)"),
}


# CURA_GCODE_VARIABLE
#   A variable of a Cura G-code text: "{material_standby_temperature}" or, with the extruder it is read from,
#   "{material_print_temperature, 1}". Group 1 is the setting's name.
CURA_GCODE_VARIABLE = re.compile(r'\{\s*([a-z_][a-z_0-9]*)\s*(?:,[^}]*)?\}')

# CURA_FILLED_BY_THE_PROFILES
#   Settings that a slice takes from its print and filament profiles, whatever default the machine's definition
#   gives them (in Cura the quality and material profiles are applied over the definition). A machine definition
#   that states one (38 state material_print_temperature_layer_0, a few layer_height or infill_sparse_density) is
#   not a reason to fix it for every print, so they are never written into the block's values.
CURA_FILLED_BY_THE_PROFILES = frozenset((
    'material_print_temperature', 'material_print_temperature_layer_0', 'material_initial_print_temperature',
    'material_final_print_temperature', 'material_bed_temperature', 'material_bed_temperature_layer_0',
    'build_volume_temperature', 'layer_height', 'layer_height_0', 'infill_sparse_density', 'wall_thickness',
    'top_bottom_thickness', 'speed_travel', 'speed_print', 'retraction_amount', 'retraction_speed'))


def cura_gcode_values(cura, def_id, texts):
    """The machine's own values for the variables of its G-code: {setting: value}.

    cura    the definitions reader.
    def_id  the machine's definition.
    texts   the G-code texts of the machine (start, end, extruders').

    A variable is given a value when a definition of the machine's own chain states it (the "overrides" of the
    definition or of a parent: Dagoma's dagoma_disco.def.json sets material_standby_temperature to 90, which its
    start and end G-code use in "M109 R{material_standby_temperature}") and Cura's value for it can be worked out
    here (effective()). A setting that only fdmprinter.def.json declares is the program's default, not the
    machine's, and is left to whoever prints the G-code; so are the settings of CURA_FILLED_BY_THE_PROFILES and the
    G-code texts themselves."""
    stated = cura.properties(def_id)[0]
    values = {}
    for name in sorted({n for text in texts if isinstance(text, str) for n in CURA_GCODE_VARIABLE.findall(text)}):
        if name not in stated or name in CURA_FILLED_BY_THE_PROFILES or name.endswith('_gcode'):
            continue
        value = cura.effective(def_id, name)
        if isinstance(value, (bool, int, float, str)):
            values[name] = value
    return values


def cura_machine_gcode(cura, def_id):
    """The G-code block of a Cura machine definition and its extruders, or None if the definition is unknown.
    A template that Cura computes with a value expression is evaluated when it only uses text and fixed values of the
    definition (cura_text_expression; listed in "evaluated"); otherwise it is left out (listed in "expressions")."""
    if def_id not in cura.defs:
        return None
    values, where, meta = cura.resolve(def_id)
    templates, keys, origin, expressions, evaluated, decisions = {}, {}, {}, {}, {}, {}
    for k, neutral in CURA_KEYS.items():
        if k not in values:
            continue
        dv, ex = values[k]
        decision = CURA_TEXT_AS_EXPRESSION.get((where[k], k)) if ex is None and isinstance(dv, str) else None
        if decision:
            ex = dv.replace('\n', '\\n')
            decisions[neutral] = decision
        text = cura_text_expression(ex, values) if ex is not None else None
        if text is not None:
            templates[neutral] = text
            keys[neutral] = k
            origin[neutral] = where[k]
            evaluated[neutral] = ex
        elif ex is not None:
            expressions[neutral] = ex
        elif isinstance(dv, str):
            templates[neutral] = dv
            keys[neutral] = k
            origin[neutral] = where[k]
    trains = meta.get('machine_extruder_trains') or {}
    # Cura enables the first machine_extruder_count extruders of the trains a definition lists (Deltacomb: 4 trains,
    # 1 extruder by default): the G-code of the others is never written.
    count = cura.effective(def_id, 'machine_extruder_count')
    if isinstance(count, int) and not isinstance(count, bool) and 0 < count < len(trains):
        trains = {i: trains[i] for i in sorted(trains, key=lambda x: int(x))[:count]}
    for k, neutral in CURA_EXTRUDER_KEYS.items():
        per = []
        for i in sorted(trains, key=lambda x: int(x)):
            eid = trains[i]
            if eid not in cura.defs:
                per.append(None)
                continue
            ev, ew, _ = cura.resolve(eid)
            dv, ex = ev.get(k, (None, None))
            if ex is not None:
                expressions.setdefault(neutral, []).append(ex)
            per.append(dv if ex is None and isinstance(dv, str) else None)
        if any(per):
            templates[neutral] = per
            keys[neutral] = k
            origin[neutral] = [cura.defs[trains[i]][0] if trains[i] in cura.defs else None
                               for i in sorted(trains, key=lambda x: int(x))]
    # Cura's own value of relative_extrusion: stated by the definition, or fdmprinter's rule (relative with the
    # "RepRap (RepRap)" flavor).
    out = {'preset': def_id, 'templates': templates, 'keys': keys, 'from': origin,
           'relative_extrusion': bool(cura.effective(def_id, 'relative_extrusion')),
           'flavor': cura.effective(def_id, 'machine_gcode_flavor')}
    texts = [t for t in templates.values() if isinstance(t, str)] + \
        [t for per in templates.values() if isinstance(per, list) for t in per if t]
    machine_values = cura_gcode_values(cura, def_id, texts)
    if machine_values:
        out['values'] = machine_values
    if expressions:
        out['expressions'] = expressions
    if evaluated:
        out['evaluated'] = evaluated
    if decisions:
        out['decision'] = decisions
    return out


# The variables of the OrcaSlicer family that Tisma Slicer renames to PrusaSlicer's when it converts a G-code template,
# as its bundles show (the same template in the source program and in the bundle). Only used to convert the start and
# end G-code for the engine's simple variables (profile.settings); the G-code block keeps the source's own names.
_KEYS_MAP = re.compile(r's_keys_map_(\w+)\s*\{(.*?)\};', re.S)
_KEY_VALUE = re.compile(r'\{\s*"([^"]+)"\s*,\s*(\w+)\s*\}')
_ADD = re.compile(r'this->add(?:_nullable)?\(\s*"(\w+)"\s*,\s*coEnums?\s*\)')
_ENUM_TYPE = re.compile(r'(?:ConfigOptionEnums?<|set_enum<)(\w+)>')


def enum_values(print_config_cpp):
    """{option: {value: the program's constant for it}} of the enum options of a PrintConfig.cpp (its
    s_keys_map_<Type> tables and the type each this->add("option", coEnum) uses)."""
    text = open(print_config_cpp, encoding='utf-8', errors='replace').read()
    maps = {m.group(1): dict(_KEY_VALUE.findall(m.group(2))) for m in _KEYS_MAP.finditer(text)}
    out = {}
    adds = list(_ADD.finditer(text))
    for i, m in enumerate(adds):
        block = text[m.end():adds[i + 1].start() if i + 1 < len(adds) else len(text)]
        block = block.split('this->add', 1)[0]
        t = _ENUM_TYPE.search(block)
        if t and t.group(1) in maps:
            out[m.group(1)] = maps[t.group(1)]
    return out


def value_names(source_cpp, prusa_cpp):
    """{option: {source value: PrusaSlicer value}} of the enum options both programs have whose values the source
    program names otherwise: the same constant of the program (OrcaSlicer's seam "back" and PrusaSlicer's "rear" are
    both spRear). A value whose constant PrusaSlicer does not have is left out."""
    src, prusa = enum_values(source_cpp), enum_values(prusa_cpp)
    out = {}
    for option, values in src.items():
        if option not in prusa:
            continue
        by_const = {const: v for v, const in prusa[option].items()}
        names = {v: by_const.get(const) for v, const in values.items()}
        if any(v != p for v, p in names.items()):
            out[option] = names
    return out


def orca_machine_model(folder, name):
    """The machine_model preset (the printer model: family, default materials, pictures) of an OrcaSlicer-style
    vendor folder, by name, or None."""
    for f in sorted(glob.glob(os.path.join(folder, 'machine', '*.json'))):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get('type') == 'machine_model' and d.get('name') == name:
            return d
    return None


ORCA_TO_PRUSA = {'nozzle_temperature_initial_layer': 'first_layer_temperature', 'nozzle_temperature': 'temperature',
                 'bed_temperature_initial_layer_single': 'first_layer_bed_temperature',
                 'bed_temperature_initial_layer': 'first_layer_bed_temperature',
                 'initial_no_support_extruder': 'initial_extruder', 'initial_layer_print_height': 'first_layer_height',
                 'printable_height': 'max_print_height', 'adaptive_bed_mesh_min': 'first_layer_print_min',
                 'adaptive_bed_mesh_max': 'first_layer_print_max', 'retraction_length': 'retract_length',
                 'z_hop': 'retract_lift', 'spiral_mode': 'spiral_vase',
                 # The scarf seam: Tisma Slicer's converter keeps only its start height.
                 'seam_slope_type': 'scarf_seam_placement', 'seam_slope_entire_loop': 'scarf_seam_entire_loop',
                 'seam_slope_min_length': 'scarf_seam_length',
                 'seam_slope_inner_walls': 'scarf_seam_on_inner_perimeters'}
_SPAN = re.compile(r'\[[^\]\n]*\]|\{[^}\n]*\}')
_WORD = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


def to_prusa_names(text):
    return _SPAN.sub(lambda m: _WORD.sub(lambda w: ORCA_TO_PRUSA.get(w.group(0), w.group(0)), m.group(0)), text)


# The default values of a program's options (its PrintConfig.cpp), for the variables a G-code uses that a preset does
# not set: the program takes them from there.
_DEFAULT = re.compile(r'set_default_value\(\s*new\s+ConfigOption(\w+?)(?:<[^>]*>)?\s*(\(|\{)(.*?)(\)|\})\s*\)\s*;',
                      re.S)


def _default_value(kind, body):
    body = body.strip()
    items = [x.strip() for x in re.split(r',(?![^{]*\})', body) if x.strip()] if body else []

    def one(x, scalar):
        x = x.strip().rstrip('f').strip()
        if scalar == 'Bool':
            return {'true': True, 'false': False, '1': True, '0': False}.get(x)
        if scalar in ('Int', 'Float', 'Percent'):
            try:
                n = float(x.rstrip('.'))
            except ValueError:
                return None
            return int(n) if scalar == 'Int' or n == int(n) else n
        if scalar == 'String':
            m = re.fullmatch(r'L?\(?"((?:\\.|[^"\\])*)"\)?', x)
            return m.group(1) if m else None
        return None
    base = kind[:-1] if kind.endswith('s') and kind[:-1] in ('Bool', 'Int', 'Float', 'Percent', 'String') else None
    if base:
        values = [one(x, base) for x in items]
        return values if all(v is not None for v in values) else None
    if kind in ('Bool', 'Int', 'Float', 'Percent', 'String'):
        return one(body, kind) if body else ('' if kind == 'String' else None)
    return None


def program_defaults(print_config_cpp):
    """{key: default value} of the options of a PrintConfig.cpp whose default is a plain yes/no, number or text, or a
    list of them."""
    text = open(print_config_cpp, encoding='utf-8', errors='replace').read()
    out = {}
    for m in re.finditer(r'this->add(?:_nullable)?\("(\w+)",\s*co\w+\)', text):
        rest = text[m.end():m.end() + 4000]
        nxt = re.search(r'this->add', rest)
        rest = rest[:nxt.start()] if nxt else rest
        d = _DEFAULT.search(rest)
        if d:
            v = _default_value(d.group(1), d.group(3))
            if v is not None:
                out.setdefault(m.group(1), v)
    return out


# How the programs rewrite an old name when they load a preset (their PrintConfig.cpp, handle_legacy).
LEGACY_RENAMES = {'crealityprint': {'filament_start_gcode': [('initial_layer_height', 'first_layer_height')]}}
