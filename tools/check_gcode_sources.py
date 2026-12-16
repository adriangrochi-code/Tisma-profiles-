#!/usr/bin/env python3
"""
=======================================================================================================================
 check_gcode_sources.py -- the pack's G-code against the originals, read independently of the converter
=======================================================================================================================

 What it is
   The check that the G-code of the pack is the G-code of its original program. It reads every original with its own
   code, written from the way each program loads its profiles, and compares it with what tools/convert.py wrote. It
   shares nothing with the converter (it imports neither convert.py nor upstream.py): a mistake in how the converter
   reads a source cannot hide here, as it could while this check called the converter's own readers.

 What it compares, for every FFF printer variant of the pack
   - Every G-code option of the printer in its original program, both ways: an option the original has and the pack
     lacks, a template of the pack that is no option of the original, and the text of each.
   - What that G-code runs with: relative or absolute extrusion, the firmware, the bed, the height and the nozzle.
   - For Cura, the start and end G-code of each extruder the machine uses.
   And for every filament, its start and end G-code.
   For the OrcaSlicer family, also every value of the source program that the pack hands to the macros (a printer's
   gcode.values, a filament's source_values.values): the temperatures and speeds the G-code is written with.

 How each original is read
   PrusaSlicer / Tisma Slicer bundle (.ini)   [libslic3r/PresetBundle.cpp, Config.cpp of Tisma Slicer]
     boost read_ini (a value is the text after "=", trimmed; lines that start with ";" or "#" are comments);
     flatten_configbundle_hierarchy (a section's own keys win, then its parents from the last listed to the first;
     an unknown parent is skipped); a printer's G-code is one text read with unescape_string_cstyle, a filament's a
     list of texts read with unescape_strings_cstyle; an option no section states has the program's default
     (PrintConfig.cpp).
   OrcaSlicer family (.json)   [libslic3r/PresetBundle.cpp, Config.cpp, PrintConfig.cpp, Preset.cpp of each program]
     Only the files the vendor's index lists (machine_list, filament_list: name and sub_path), each by the "name"
     in the file; "inherits" then "include" (an included preset gives what it states other than the default) then
     the file's own keys; a key that is no printer option of the program is dropped (handle_legacy,
     remove_invalid_keys) and an old name is read as its option; a single-text option written as a list is its
     elements joined with ","; a text goes through unescape_string_cstyle, the texts of a list option stay as they
     are; an option nothing states has the program's default.
   UltiMaker Cura (.def.json)   [Uranium, UM/Settings/DefinitionContainer.py]
     The files of the "inherits" chain merged key by key and property by property; a setting's value is its "value"
     when one is stated anywhere in the chain (fdmprinter.def.json included), else its "default_value"; a "value"
     text is a Python expression. Only the first machine_extruder_count extruder trains are used.

 Recorded exceptions (each is a rule of the pack, documented in docs/FORMAT.md)
   - A block with source.decision (owner's decisions): its text is compared with the source the decision names.
   - A variant with source_decisions["machine.bed"]: its bed is not compared.
   - Belt printers: the bed's length is the pack's own (the original writes a nominal 2000 or 9999 mm).
   - Cura's "default value" (with a space), which Cura ignores: read as "default_value" (CURA_MISSPELT_PROPERTY).
   - A text of spaces only (the family's default for a filament's G-code is one space) equals no template.

 Usage
   python3 tools/check_gcode_sources.py <pack> <upstream.args> <Tisma Slicer resources/profiles> \\
                                        <Tisma Slicer src/libslic3r/PrintConfig.cpp> [<report.json>]
   upstream.args: what tools/fetch_sources.py prints (--upstream=REPOSITORY=FOLDER, --official-bundle=INI=...).
   Preset.cpp is read from the folder of PrintConfig.cpp. Exits with 1 and lists every difference found.

 Units and conventions
   Lengths in mm. Texts are compared byte for byte (their UTF-8 bytes), with no tolerance for spaces, line ends or
   comments. "kind" in the output is the way the original was read: ini, json or cura.
=======================================================================================================================
"""

import ast
import collections
import glob
import json
import os
import re
import sys

# =====================================================================================================================
# Configuration
# =====================================================================================================================

# INI_SPACE
#   What boost's read_ini trims from the ends of a line, a key and a value (std::isspace on single bytes): these six
#   characters. Not Python's strip(), which also takes Unicode spaces such as the U+2029 that ends the end G-code of
#   Creality Print's CR-10 and Ender-3 V2.
INI_SPACE = ' \t\n\v\f\r'

# LENGTH_TOLERANCE_MM
#   How far a bed corner or a height of the pack may be from the original's and still be the same (the pack writes
#   numbers with three decimals). Default 0.011; a larger value would hide a wrong bed.
LENGTH_TOLERANCE_MM = 0.011

# CURA_MISSPELT_PROPERTY
#   Cura's seckit_skgo and seckit_sktank write the end G-code under "default value" (with a space). Cura does not
#   know that property and prints fdmprinter's end G-code; the pack takes the text the definition's author wrote
#   (docs/FORMAT.md, "Texto como lo lee el programa"). True reads it as the pack does; False shows the difference.
CURA_MISSPELT_PROPERTY = True

# The OrcaSlicer everything else was forked from: the definitions used for a fork whose checkout has only its
# profiles (VertexSlice, an OrcaSlicer for belt printers).
ORCA_REPOSITORY = 'https://github.com/SoftFever/OrcaSlicer'
CURA_REPOSITORY = 'https://github.com/Ultimaker/Cura'

# Keys of a preset file that are labels of the file, not options.
JSON_LABELS = ('name', 'type', 'instantiation', 'inherits', 'from', 'setting_id', 'include', 'version', 'is_custom',
               'url', 'filament_id', 'description', 'renamed_from')

# The findings that do not fail the check: equal texts, and the recorded exceptions above.
PASSING = ('equal', 'by a recorded decision')

# The words by which a block's source.decision (written by tools/convert.py) says what kind of decision it is.
#   DECISION_TEXT_AS_EXPRESSION  upstream.CURA_TEXT_AS_EXPRESSION: a text Cura prints as it is, read as the
#                                expression it was (Z-Bolt Classic's end G-code)
#   DECISION_OTHER_PROGRAM       convert.GCODE_FROM_CURA_DEFINITION: a bundle printer with the G-code of Cura's
#                                definition of the same machine (the small Geeetech); its bed and firmware stay the
#                                bundle's and are not compared with Cura's
# If a decision is reworded in the converter, the check stops recognising it and reports the difference.
DECISION_TEXT_AS_EXPRESSION = 'evaluated as the value it was'
DECISION_OTHER_PROGRAM = 'same machine'


# =====================================================================================================================
# Texts as the programs read them
# =====================================================================================================================

def unescape_string(text):
    """unescape_string_cstyle (Config.cpp): "\\n" is a line break, "\\r" a return, a backslash before any other
    character is dropped. Returns (text, ok); ok is False when the text ends in a lone backslash, which the program
    refuses."""
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '\\':
            i += 1
            if i == len(text):
                return ''.join(out), False
            c = {'r': '\r', 'n': '\n'}.get(text[i], text[i])
        out.append(c)
        i += 1
    return ''.join(out), True


def unescape_strings(text):
    """unescape_strings_cstyle (Config.cpp): the texts of a list written on one line, separated by ";". A text in
    quotes is unescaped as above; a text without quotes is taken as it is up to the next ";"."""
    out, i, n = [], 0, len(text)
    if not text:
        return out
    while True:
        while i < n and text[i] in ' \t':
            i += 1
        if i == n:
            return out
        buf = []
        if text[i] == '"':
            i += 1
            while i < n and text[i] != '"':
                c = text[i]
                if c == '\\':
                    i += 1
                    if i == n:
                        return out
                    c = {'r': '\r', 'n': '\n'}.get(text[i], text[i])
                buf.append(c)
                i += 1
            if i == n:
                return out
            i += 1
        else:
            while i < n and text[i] != ';':
                buf.append(text[i])
                i += 1
        out.append(''.join(buf))
        if i == n:
            return out
        while i < n and text[i] in ' \t':
            i += 1
        if i == n or text[i] != ';':
            return out
        i += 1
        if i == n:
            out.append('')
            return out


def cpp_literal(text):
    """The characters of a C++ string literal's content (the defaults in PrintConfig.cpp)."""
    return text.encode('utf-8').decode('unicode_escape').encode('latin-1').decode('utf-8')


# =====================================================================================================================
# What a program's sources say about its options
# =====================================================================================================================

class Program:
    """The options of a program, from its PrintConfig.cpp and Preset.cpp (folder: its src/libslic3r).

    types           {option: type} (coString, coStrings, coBool...)
    gcode_options   the printer's single-text options whose name ends in "_gcode" (s_Preset_printer_options)
    defaults        {G-code option: the program's default text}
    legacy          {old key: the option it is read as} for G-code options (handle_legacy)"""

    def __init__(self, folder):
        with open(os.path.join(folder, 'PrintConfig.cpp'), encoding='utf-8', errors='replace') as f:
            self.config = f.read()
        with open(os.path.join(folder, 'Preset.cpp'), encoding='utf-8', errors='replace') as f:
            preset = f.read()
        self.types = dict(re.findall(r'this->add\("(\w+)",\s*(co\w+)\)', self.config))
        listed = re.search(r's_Preset_printer_options\s*\{(.*?)\};', preset, re.S)
        printer_options = set(re.findall(r'"([a-z0-9_]+)"', listed.group(1))) if listed else set()
        self.gcode_options = sorted(k for k in printer_options if self.types.get(k) == 'coString'
                                    and k.endswith('_gcode'))
        self.defaults = {k: cpp_literal(self.default(k) or '""')[1:-1] for k in self.gcode_options}
        self.legacy = {'tool_change_gcode': 'change_filament_gcode'} \
            if re.search(r'opt_key == "tool_change_gcode"', self.config) else {}
        # Creality Print's handle_legacy renames a variable inside the filament start G-code when it loads it.
        self.renames_initial_layer_height = bool(re.search(
            r'opt_key == "filament_start_gcode" && value\.find\("initial_layer_height"\)', self.config))

    def default(self, key):
        """The argument of an option's default as PrintConfig.cpp writes it ('true', '"G28\\n"', '200.0'), or None."""
        declared = re.search(r'this->add\("%s",\s*co\w+\);(.*?)(?=this->add\()' % re.escape(key), self.config, re.S)
        found = re.search(r'set_default_value\(new ConfigOption\w+(?:<\w+>)?\s*[({](.*?)[)}]\s*\)\s*;',
                          declared.group(1), re.S) if declared else None
        return found.group(1).strip() if found else None


# =====================================================================================================================
# PrusaSlicer / Tisma Slicer bundles
# =====================================================================================================================

def read_ini(path, problems):
    """boost::property_tree::read_ini: {section: {key: value}} in file order. A section left empty is dropped; a
    section or a key written twice is an error of the program (reported in problems). The file is read as bytes and
    cut at line feeds only; a line, a key and a value are trimmed of INI_SPACE and nothing else."""
    tree, section, name = collections.OrderedDict(), None, None
    with open(path, 'rb') as f:
        lines = f.read().decode('utf-8').split('\n')
    for raw in lines:
        line = raw.strip(INI_SPACE)
        if not line or line[0] in ';#':
            continue
        if line[0] == '[':
            if section is not None and not section and name in tree:
                del tree[name]
            name = line[1:line.find(']')].strip(INI_SPACE)
            if ':' in name:
                # "[filament: Name]": the pack knows the preset without the space after the colon.
                name = '%s:%s' % tuple(part.strip(INI_SPACE) for part in name.split(':', 1))
            if name in tree:
                problems.append('%s: section [%s] twice' % (os.path.basename(path), name))
            section = tree.setdefault(name, collections.OrderedDict())
        elif section is not None and line.find('=') > 0:
            key = line[:line.find('=')].strip(INI_SPACE)
            value = line[line.find('=') + 1:].strip(INI_SPACE)
            if key in section:
                problems.append('%s: key %s twice in [%s]' % (os.path.basename(path), key, name))
            else:
                section[key] = value
    return tree


class IniBundle:
    """A bundle and its flattened sections (flatten_configbundle_hierarchy)."""

    def __init__(self, path, problems):
        self.name = os.path.basename(path)
        self.tree = read_ini(path, problems)
        self.problems = problems
        self.flat = {}

    def section(self, group, name, depth=0):
        """The values of [group:name] with its parents': {key: value as written}, or None if there is none.
        group is "printer" or "filament"."""
        if (group, name) in self.flat:
            return self.flat[(group, name)]
        node = self.tree.get('%s:%s' % (group, name))
        if node is None:
            return None
        out = collections.OrderedDict((k, v) for k, v in node.items() if k != 'inherits')
        # The last parent listed is applied first, and a key already there is kept: later parents win.
        for parent in reversed(unescape_strings(node.get('inherits', ''))):
            values = self.section(group, parent, depth + 1) if depth < 40 else None
            if values is None:
                self.problems.append('%s: [%s:%s] inherits "%s", which is not in the bundle' % (
                    self.name, group, name, parent))
                continue
            for k, v in values.items():
                if k != 'renamed_from' and k not in out:
                    out[k] = v
        self.flat[(group, name)] = out
        return out


# =====================================================================================================================
# OrcaSlicer family
# =====================================================================================================================

class JsonVendor:
    """The presets of one kind ("machine" or "filament") that a vendor's index lists, resolved as the program does.

    profiles -- resources/profiles of the program's checkout
    vendor   -- the vendor's folder and index name ("Creality")
    program  -- the Program of that checkout
    base     -- the JsonVendor of the shared filament library, whose presets a filament may inherit, or None"""

    def __init__(self, profiles, vendor, program, problems, kind='machine', base=None):
        self.program, self.problems, self.vendor, self.kind, self.base = program, problems, vendor, kind, base
        self.options = program.gcode_options if kind == 'machine' else ['filament_start_gcode', 'filament_end_gcode']
        self.entries = collections.OrderedDict()  # preset name -> (place in the index, sub_path, the file)
        self.cache = {}
        with open(os.path.join(profiles, vendor + '.json'), encoding='utf-8') as f:
            index = json.load(f)
        for place, listed in enumerate(index.get(kind + '_list') or []):
            try:
                with open(os.path.join(profiles, vendor, listed['sub_path']), encoding='utf-8') as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue  # not in a sparse checkout, or not JSON: the pack cannot have it either
            name = doc.get('name') or listed.get('name')
            if name in self.entries:
                problems.append('%s: preset "%s" twice in the index' % (vendor, name))
                continue  # the program keeps the first
            self.entries[name] = (place, listed['sub_path'], doc)

    def stated(self, doc):
        """What one file states: ({G-code option: text, or list of texts for a filament}, {other key: value})."""
        gcode, other = collections.OrderedDict(), {}
        for key, value in doc.items():
            if key.lower() in JSON_LABELS:
                continue
            key = self.program.legacy.get(key, key)
            if key not in self.options:
                other[key] = value
            elif self.kind == 'filament':
                texts = [x for x in value if isinstance(x, str)] if isinstance(value, list) \
                    else unescape_strings(str(value))
                if key == 'filament_start_gcode' and self.program.renames_initial_layer_height:
                    texts = [x.replace('initial_layer_height', 'first_layer_height') for x in texts]
                gcode[key] = texts
            else:
                if isinstance(value, list) and all(isinstance(x, str) for x in value):
                    value = ','.join(value)
                if isinstance(value, str):
                    gcode[key], ok = unescape_string(value)
                    if not ok:
                        self.problems.append('%s: %s ends in a lone backslash' % (self.vendor, key))
        return gcode, other

    def resolve(self, name, depth=0):
        """(G-code options, other values) that a preset and its parents and includes state."""
        if name in self.cache:
            return self.cache[name]
        place, _, doc = self.entries[name]
        gcode, other = collections.OrderedDict(), {}
        parent = doc.get('inherits')
        if parent and depth < 40:
            owner = self if parent in self.entries else self.base if self.base and parent in self.base.entries \
                else None
            if owner is None:
                self.problems.append('%s: "%s" inherits "%s", which the index does not list' % (
                    self.vendor, name, parent))
            else:
                if owner is self and self.entries[parent][0] > place:
                    self.problems.append('%s: "%s" inherits "%s", listed after it' % (self.vendor, name, parent))
                parent_gcode, parent_other = owner.resolve(parent, depth + 1)
                gcode.update(parent_gcode)
                other.update(parent_other)
        includes = doc.get('include') or []
        for included in ([includes] if isinstance(includes, str) else includes):
            if included not in self.entries or depth >= 40:
                self.problems.append('%s: "%s" includes "%s", which the index does not list' % (
                    self.vendor, name, included))
                continue
            included_gcode, included_other = self.resolve(included, depth + 1)
            # An included preset gives its difference against the program's default.
            gcode.update((k, v) for k, v in included_gcode.items() if v != self.program.defaults.get(k, ''))
            other.update(included_other)
        own_gcode, own_other = self.stated(doc)
        gcode.update(own_gcode)
        other.update(own_other)
        self.cache[name] = (gcode, other)
        return gcode, other

    def final(self, name):
        """As resolve(), with the program's default for each printer G-code option that nothing states."""
        gcode, other = self.resolve(name)
        out = dict(self.program.defaults) if self.kind == 'machine' else {}
        out.update(gcode)
        return out, other


# =====================================================================================================================
# UltiMaker Cura
# =====================================================================================================================

def merge(first, second):
    """Uranium's _mergeDicts: second over first, dictionaries merged key by key."""
    out = json.loads(json.dumps(first))
    for key, value in second.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def find_setting(tree, key):
    """The declaration of a setting in a "settings" tree (it may be a child of another), or None."""
    if key in tree and isinstance(tree[key], dict):
        return tree[key]
    for value in tree.values():
        if isinstance(value, dict):
            found = find_setting(value, key)
            if found is not None:
                return found
    return None


class CuraDefinitions:
    """Cura's machine and extruder definitions (resources/definitions, resources/extruders)."""

    def __init__(self, resources):
        self.folders = [os.path.join(resources, 'definitions'), os.path.join(resources, 'extruders')]
        self.cache = {}

    def load(self, def_id):
        for folder in self.folders:
            path = os.path.join(folder, def_id + '.def.json')
            if os.path.exists(path):
                with open(path, encoding='utf-8') as f:
                    return json.load(f)
        return None

    def merged(self, def_id, depth=0):
        """The definition merged over its parents (_resolveInheritance), or None if there is no such file."""
        if def_id not in self.cache:
            doc = self.load(def_id)
            if doc is not None and doc.get('inherits') and depth < 30:
                base = self.merged(doc['inherits'], depth + 1)
                doc = merge(base, doc) if base is not None else doc
            self.cache[def_id] = doc
        return self.cache[def_id]

    def properties(self, def_id, key):
        """The properties of a setting: its declaration with the chain's overrides over it."""
        doc = self.merged(def_id) or {}
        props = dict(find_setting(doc.get('settings') or {}, key) or {})
        props.update((doc.get('overrides') or {}).get(key) or {})
        if CURA_MISSPELT_PROPERTY and 'default value' in props:
            props['default_value'] = props['default value']
        return props

    def effective(self, def_id, key, depth=0):
        """(the value Cura gives the setting, how): how is "default_value", "value" (stated or worked out from its
        expression) or "unevaluated" (an expression this check cannot work out; the value is then its text)."""
        props = self.properties(def_id, key)
        if 'value' not in props:
            return props.get('default_value'), 'default_value'
        if not isinstance(props['value'], str):
            return props['value'], 'value'
        try:
            return self.evaluate(ast.parse(props['value'].strip(), mode='eval').body, def_id, depth), 'value'
        except (ValueError, SyntaxError, TypeError):
            return props['value'], 'unevaluated'

    def evaluate(self, node, def_id, depth):
        """The result of the Python expressions the definitions use for G-code and for the settings it depends on:
        fixed values, other settings, ==, !=, and, or, not, + and "a if test else b". Anything else: ValueError."""
        if depth > 10:
            raise ValueError('too deep')
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            value, how = self.effective(def_id, node.id, depth + 1)
            if how == 'unevaluated' or value is None:
                raise ValueError(node.id)
            return value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.evaluate(node.left, def_id, depth) + self.evaluate(node.right, def_id, depth)
        if isinstance(node, ast.IfExp):
            chosen = node.body if self.evaluate(node.test, def_id, depth) else node.orelse
            return self.evaluate(chosen, def_id, depth)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            same = self.evaluate(node.left, def_id, depth) == self.evaluate(node.comparators[0], def_id, depth)
            return same if isinstance(node.ops[0], ast.Eq) else not same
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not self.evaluate(node.operand, def_id, depth)
        if isinstance(node, ast.BoolOp):
            results = [self.evaluate(value, def_id, depth) for value in node.values]
            return all(results) if isinstance(node.op, ast.And) else any(results)
        raise ValueError(type(node).__name__)


# =====================================================================================================================
# Reading the pack
# =====================================================================================================================

def merged_block(model, variant):
    """A variant's G-code block: the model's common block with the variant's own keys over it."""
    common, own = model['common'].get('gcode') or {}, variant.get('gcode') or {}
    block = dict(common, **own)
    for key in ('templates', 'keys', 'from', 'source'):
        block[key] = dict(common.get(key) or {}, **(own.get(key) or {}))
    return block


def merged_settings(model, variant):
    """A variant's settings: the model's common settings with the variant's own over them, group by group."""
    out = json.loads(json.dumps(model['common'].get('settings') or {}))
    for group, items in (variant.get('settings') or {}).items():
        if isinstance(items, dict):
            out.setdefault(group, {}).update(items)
        else:
            out[group] = items
    return out


def truth(value):
    """A yes/no of a profile ("1", "true", true, ["1"]) as a bool; None stays None."""
    if isinstance(value, list):
        value = value[0] if value else None
    if value is None or isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true')


def number(value):
    """The first number of a profile's value ("0.4", ["0.4"], "0.4,0.4"), or None."""
    if isinstance(value, list):
        value = value[0] if value else None
    try:
        return float(str(value).split(',')[0].split(';')[0])
    except (TypeError, ValueError):
        return None


def corners(value):
    """The corners of a bed ("0x0,200x0,...", or a list of "XxY") as [(x, y)], or None when it is not one."""
    if isinstance(value, list):
        value = ','.join(str(x) for x in value)
    out = []
    for corner in str(value or '').split(','):
        if 'x' in corner:
            try:
                out.append(tuple(float(c) for c in corner.strip().split('x')))
            except ValueError:
                return None
    return out or None


def box(points):
    return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
            max(p[1] for p in points))


# =====================================================================================================================
# Comparisons
# =====================================================================================================================

def where_they_part(got, text):
    """The first place two texts differ, with the texts around it, for the report."""
    i = next((i for i, (a, b) in enumerate(zip(got, text)) if a != b), min(len(got), len(text)))
    return 'at %d: pack %r, original %r' % (i, got[max(0, i - 20):i + 40], text[max(0, i - 20):i + 40])


def compare_options(where, expected, block, found, kind, decided=()):
    """The G-code options of one printer, both ways.

    expected -- {source key: text} for every G-code option of the printer in its program ('' when it has none)
    block    -- the pack's block (templates by pack name, keys: pack name -> source key)
    decided  -- the source keys whose text an owner's decision takes from elsewhere"""
    have = {block['keys'].get(name, name): text for name, text in block['templates'].items()
            if not isinstance(text, list)}  # the per-extruder lists of Cura are compared apart
    for key, text in expected.items():
        got = have.pop(key, None) or ''
        if got.encode('utf-8') == (text or '').encode('utf-8'):  # byte for byte
            found['equal (%s)' % kind].append('%s %s' % (where, key))
        elif key in decided:
            found['by a recorded decision (%s)' % kind].append('%s %s' % (where, key))
        elif not got:
            found['in the original, not in the pack (%s)' % kind].append('%s %s: %r' % (where, key, text[:80]))
        elif not text:
            found['in the pack, empty in the original (%s)' % kind].append('%s %s: %r' % (where, key, got[:80]))
        else:
            found['text differs (%s)' % kind].append('%s %s %s' % (where, key, where_they_part(got, text)))
    for key, got in have.items():
        if got:
            found['in the pack, not an option of the original (%s)' % kind].append('%s %s: %r' % (where, key,
                                                                                            got[:60]))


def compare_machine(where, original, machine, block, belt, found, flavors, kind, skip=()):
    """What the G-code runs with.

    original -- {'relative': yes/no, 'flavor': the program's name, 'bed': [(x, y)], 'height': mm, 'nozzle': mm};
                a None is not compared
    machine  -- the pack's machine settings; block -- its G-code block (relative_extrusion)
    belt     -- a belt printer: only the width of its bed is compared
    skip     -- settings an owner's decision takes from elsewhere ("machine.bed")"""
    relative = block.get('relative_extrusion')
    relative = machine.get('relative_extrusion') if relative is None else relative
    if original.get('relative') is not None and bool(relative) != bool(original['relative']):
        found['relative extrusion differs (%s)' % kind].append('%s: pack %s, original %s' % (
            where, relative, original['relative']))
    flavors[(kind, str(original.get('flavor')), str(machine.get('flavor')))] += 1
    if machine.get('flavor') is None:
        found['no firmware in the pack (%s)' % kind].append(where)
    bed = [tuple(p) for p in machine.get('bed') or []]
    if original.get('bed') and 'machine.bed' not in skip:
        if not bed:
            found['bed differs (%s)' % kind].append('%s: none in the pack' % where)
        else:
            a, b = box(original['bed']), box(bed)
            sides = (0, 2) if belt else (0, 1, 2, 3)
            if any(abs(a[i] - b[i]) > LENGTH_TOLERANCE_MM for i in sides):
                found['bed differs (%s)' % kind].append('%s: pack %s, original %s' % (where, b, a))
    height = machine.get('max_height')
    if original.get('height') is not None and not belt and (
            height is None or abs(float(height) - original['height']) > LENGTH_TOLERANCE_MM):
        found['height differs (%s)' % kind].append('%s: pack %s, original %s' % (where, height, original['height']))
    nozzle = machine.get('nozzle_diameter')
    nozzle = nozzle[0] if isinstance(nozzle, list) and nozzle else nozzle
    if original.get('nozzle') is not None and (nozzle is None or abs(float(nozzle) - original['nozzle']) > 1e-6):
        found['nozzle differs (%s)' % kind].append('%s: pack %s, original %s' % (where, nozzle, original['nozzle']))


def model_values(model, variant):
    """A variant's gcode.values: the model's common ones with the variant's own over them."""
    return dict((model['common'].get('gcode') or {}).get('values') or {},
                **((variant.get('gcode') or {}).get('values') or {}))


def compare_values(where, given, original, found, kind, skip=()):
    """The values of the source program that the pack gives for the variables of the macros (a printer's
    gcode.values, a filament's source_values.values), each against what the same preset states in the program.

    given    -- {source key: value} of the pack
    original -- {source key: value} the preset and its parents state, read independently
    skip     -- keys whose value is the program's default, not stated by any preset (the block's program_defaults)

    A wrong value here is a wrong temperature or speed in the G-code a macro writes: OrcaSlicer's Flashforge
    Creator 5 filaments inherit a preset of the shared library, and reading that preset's parents from the vendor's
    own folder gave them a first layer 15 degrees colder than the program's."""
    for key, value in given.items():
        if key in skip or key in JSON_LABELS:
            continue
        if key not in original:
            found['value the original preset does not state (%s)' % kind].append('%s %s: %r' % (where, key, value))
        elif original[key] == value:
            found['equal (%s values)' % kind].append('%s %s' % (where, key))
        else:
            found['value differs (%s)' % kind].append('%s %s: pack %r, original %r' % (
                where, key, value, original[key]))


def compare_cura_extruders(where, cura, def_id, block, found):
    """The start and end G-code of each extruder Cura enables for the machine."""
    trains = ((cura.merged(def_id) or {}).get('metadata') or {}).get('machine_extruder_trains') or {}
    count = cura.effective(def_id, 'machine_extruder_count')[0]
    for name, key in (('extruder_start', 'machine_extruder_start_code'), ('extruder_end', 'machine_extruder_end_code')):
        original = []
        for position in sorted(trains, key=int):
            text = cura.effective(trains[position], key)[0] if cura.load(trains[position]) else None
            original.append(text or None)
        if isinstance(count, int) and 0 < count < len(original):
            original = original[:count]
        got = [text or None for text in block['templates'].get(name) or []]
        for texts in (got, original):
            while texts and texts[-1] is None:
                texts.pop()
        if got == original:
            found['equal (cura extruders)'].append('%s %s' % (where, name))
        else:
            found['extruder G-code differs (cura)'].append('%s %s: pack %r, original %r' % (
                where, name, [(t or '')[:30] for t in got], [(t or '')[:30] for t in original]))


# =====================================================================================================================
# The check
# =====================================================================================================================

class Sources:
    """The originals, opened as they are asked for.

    upstreams -- {repository: checkout folder} (--upstream)
    official  -- {bundle id: .ini path} of the manufacturers' slicers converted by Tisma Slicer (--official-bundle)
    profiles  -- Tisma Slicer's resources/profiles; prusa -- the Program of Tisma Slicer"""

    def __init__(self, upstreams, official, profiles, prusa, problems):
        self.upstreams, self.official, self.profiles, self.prusa = upstreams, official, profiles, prusa
        self.problems = problems
        self.programs, self.machines, self.filaments, self.bundles = {}, {}, {}, {}
        self.cura = CuraDefinitions(os.path.join(upstreams[CURA_REPOSITORY], 'resources')) \
            if CURA_REPOSITORY in upstreams else None

    def program(self, repo):
        if repo not in self.programs:
            folder = os.path.join(self.upstreams[repo], 'src', 'libslic3r')
            if not os.path.exists(os.path.join(folder, 'PrintConfig.cpp')):
                folder = os.path.join(self.upstreams[ORCA_REPOSITORY], 'src', 'libslic3r')
            self.programs[repo] = Program(folder)
        return self.programs[repo]

    def machine_vendor(self, repo, vendor):
        if (repo, vendor) not in self.machines:
            self.machines[(repo, vendor)] = JsonVendor(
                os.path.join(self.upstreams[repo], 'resources', 'profiles'), vendor, self.program(repo), self.problems)
        return self.machines[(repo, vendor)]

    def filament_presets(self, repo):
        """{preset name: [JsonVendor that lists it]} over every vendor of a program."""
        if repo not in self.filaments:
            profiles, program = os.path.join(self.upstreams[repo], 'resources', 'profiles'), self.program(repo)
            base = JsonVendor(profiles, 'OrcaFilamentLibrary', program, self.problems, 'filament') \
                if os.path.exists(os.path.join(profiles, 'OrcaFilamentLibrary.json')) else None
            by_name = collections.defaultdict(list)
            for index in sorted(glob.glob(os.path.join(profiles, '*.json'))):
                vendor = os.path.splitext(os.path.basename(index))[0]
                if not os.path.isdir(os.path.join(profiles, vendor)):
                    continue
                try:
                    presets = base if base is not None and vendor == 'OrcaFilamentLibrary' else JsonVendor(
                        profiles, vendor, program, self.problems, 'filament', base)
                except (OSError, ValueError, KeyError):
                    continue
                for name in presets.entries:
                    by_name[name].append(presets)
            self.filaments[repo] = by_name
        return self.filaments[repo]

    def bundle(self, bundle_id):
        if bundle_id not in self.bundles:
            path = self.official.get(bundle_id) or os.path.join(self.profiles, bundle_id + '.ini')
            self.bundles[bundle_id] = IniBundle(path, self.problems) if os.path.exists(path) else None
        return self.bundles[bundle_id]


def check_printer(where, model, variant, sources, found, flavors):
    """One printer variant against its original."""
    block = merged_block(model, variant)
    settings = merged_settings(model, variant)
    machine, belt = settings.get('machine', {}), bool((settings.get('belt') or {}).get('enabled'))
    src, skip = block['source'], tuple(variant.get('source_decisions') or ())
    decision = str(src.get('decision') or '')
    if block.get('origin') == 'source_program' and block.get('dialect') == 'cura':
        cura, def_id = sources.cura, src['preset']
        if cura is None or cura.merged(def_id) is None:
            found['original not found (cura)'].append('%s: %s' % (where, def_id))
            return
        expected, decided = {}, []
        have = {block['keys'].get(name, name): text for name, text in block['templates'].items()}
        for key in ('machine_start_gcode', 'machine_end_gcode'):
            value, how = cura.effective(def_id, key)
            if how == 'unevaluated':
                found['cura expression this check cannot work out'].append('%s %s' % (where, key))
                continue
            expected[key] = value or ''
            if DECISION_TEXT_AS_EXPRESSION in decision and how == 'default_value' and isinstance(value, str) \
                    and have.get(key) != value:
                # A text Cura prints as it is, read as the expression it was (Z-Bolt Classic): the pack's text
                # must be, byte for byte, what that expression gives with the definition's own settings.
                try:
                    tree = ast.parse(value.replace('\n', '\\n').strip(), mode='eval')
                    expected[key] = cura.evaluate(tree.body, def_id, 0)
                    decided.append(key)
                except (ValueError, SyntaxError, TypeError):
                    pass
        compare_options(where, expected, block, found, 'cura')
        for key in decided:
            found['by a recorded decision (cura)'].append('%s %s' % (where, key))
        compare_cura_extruders(where, cura, def_id, block, found)
        if DECISION_OTHER_PROGRAM not in decision:
            # A bundle printer given Cura's G-code keeps the bundle's bed and firmware; they are not Cura's.
            value = lambda key: cura.effective(def_id, key)[0]
            width, depth = value('machine_width'), value('machine_depth')
            bed = None
            if isinstance(width, (int, float)) and isinstance(depth, (int, float)) \
                    and value('machine_shape') != 'elliptic':
                bed = [(-width / 2, -depth / 2), (width / 2, depth / 2)] if value('machine_center_is_zero') \
                    else [(0, 0), (width, depth)]
            compare_machine(where, {'relative': value('relative_extrusion'), 'flavor': value('machine_gcode_flavor'),
                                    'bed': bed, 'height': number(value('machine_height'))},
                            machine, block, belt, found, flavors, 'cura', skip)
    elif block.get('origin') == 'source_program':
        repo = src['repository'].rstrip('/')
        files = [x for x in block['from'].values() if isinstance(x, str)]
        vendor = collections.Counter(x.split('/')[0] for x in files).most_common(1)[0][0]
        presets = sources.machine_vendor(repo, vendor)
        if src['preset'] not in presets.entries:
            found['original not found (json)'].append('%s: "%s" is not in the index of %s' % (
                where, src['preset'], vendor))
            return
        expected, other = presets.final(src['preset'])
        compare_options(where, expected, block, found, 'json')
        if not decision:
            compare_values(where, model_values(model, variant), other, found, 'json printer',
                           skip=block.get('program_defaults') or ())
        if str(presets.entries[src['preset']][2].get('instantiation', '')).lower() != 'true':
            found['the original preset is a base, not a printer (json)'].append('%s: %s' % (where, src['preset']))
        if not decision:
            # A printer given a sibling's G-code by decision keeps its own values, not the sibling's.
            program = sources.program(repo)
            relative = truth(other['use_relative_e_distances']) if 'use_relative_e_distances' in other else \
                (program.default('use_relative_e_distances') == 'true'
                 if 'use_relative_e_distances' in program.types else True)
            compare_machine(where, {'relative': relative, 'flavor': other.get('gcode_flavor', '(default)'),
                                    'bed': corners(other.get('printable_area')),
                                    'height': number(other.get('printable_height')),
                                    'nozzle': number(other.get('nozzle_diameter'))},
                            machine, block, belt, found, flavors, 'json', skip)
    else:
        bundle = sources.bundle(src.get('bundle'))
        section = bundle.section('printer', src['section']) if bundle else None
        if section is None:
            found['original not found (ini)'].append('%s: [printer:%s] of %s' % (where, src.get('section'),
                                                                               src.get('bundle')))
            return
        expected, decided = {}, []
        for key in sources.prusa.gcode_options:
            text = unescape_string(section[key])[0] if key in section else sources.prusa.defaults[key]
            expected[key] = text
            # A key taken from a sibling section by decision: the block's "from" names that section.
            name = next((n for n, k in block['keys'].items() if k == key), None)
            sibling = block['from'].get(name)
            if decision and key not in section and sibling and sibling != 'PrintConfig.cpp':
                other_section = bundle.section('printer', sibling)
                if other_section is not None and key in other_section:
                    expected[key] = unescape_string(other_section[key])[0]
                    decided.append(key)
        compare_options(where, expected, block, found, 'ini')
        for key in decided:
            found['by a recorded decision (ini)'].append('%s %s' % (where, key))
        compare_machine(where, {'relative': truth(section.get('use_relative_e_distances', '0')),
                                'flavor': section.get('gcode_flavor', '(default)'),
                                'bed': corners(section.get('bed_shape', '0x0,200x0,200x200,0x200')),
                                'height': number(section.get('max_print_height', '200')),
                                'nozzle': number(section.get('nozzle_diameter', '0.4'))},
                        machine, block, belt, found, flavors, 'ini', skip)


def check_filament(where, doc, sources, found):
    """One filament's start and end G-code against its original (the text for the first extruder)."""
    block = doc.get('gcode') or {}
    if not block:
        return
    src = block.get('source') or {}
    have = {block.get('keys', {}).get(name, name): text for name, text in (block.get('templates') or {}).items()}
    if block.get('origin') == 'source_program':
        kind, keys = 'json filaments', ('filament_start_gcode', 'filament_end_gcode')
        listed = sources.filament_presets(src['repository'].rstrip('/')).get(src['preset']) or []
        if not listed:
            found['original not found (%s)' % kind].append('%s: %s' % (where, src['preset']))
            return
        finals = [presets.final(src['preset'])[0] for presets in listed]
        if any(final != finals[0] for final in finals[1:]):
            found['a filament preset with other G-code in another vendor (%s)' % kind].append(
                '%s: %s' % (where, src['preset']))
        original = finals[0]
        given = doc.get('source_values') or {}
        if given.get('values') and given.get('preset', src['preset']) == src['preset']:
            compare_values(where, given['values'], listed[0].resolve(src['preset'])[1], found, 'json filament')
    else:
        kind, keys = 'ini filaments', ('start_filament_gcode', 'end_filament_gcode')
        bundle = sources.bundle(src.get('bundle'))
        section = bundle.section('filament', src['section']) if bundle else None
        if section is None:
            found['original not found (%s)' % kind].append('%s: [filament:%s] of %s' % (
                where, src.get('section'), src.get('bundle')))
            return
        original = {key: unescape_strings(section[key]) for key in keys if key in section}
    for key in keys:
        texts = original.get(key) or []
        text, got = (texts[0] if texts else ''), have.get(key) or ''
        if got.encode('utf-8') == text.encode('utf-8'):
            found['equal (%s)' % kind].append('%s %s' % (where, key))
        elif not got.strip(INI_SPACE) and not text.strip(INI_SPACE):
            # The pack writes no template for a text of spaces only (the family's default is one space).
            found['equal (%s, blank)' % kind].append('%s %s' % (where, key))
        else:
            found['text differs (%s)' % kind].append('%s %s %s' % (where, key, where_they_part(got, text)))


def main():
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    pack, args_file, profiles, print_config = sys.argv[1:5]
    upstreams, official = {}, {}
    with open(args_file) as f:
        for word in f.read().split():
            if word.startswith('--upstream='):
                repo, _, folder = word[len('--upstream='):].rpartition('=')
                upstreams[repo.rstrip('/')] = folder
            elif word.startswith('--official-bundle='):
                ini = word[len('--official-bundle='):].rpartition('=')[0]
                official[os.path.splitext(os.path.basename(ini))[0]] = ini
    problems, found, flavors = [], collections.defaultdict(list), collections.Counter()
    sources = Sources(upstreams, official, profiles, Program(os.path.dirname(os.path.abspath(print_config))),
                      problems)
    vendors = os.path.join(pack, 'vendors')
    printers = 0
    for path in sorted(glob.glob(os.path.join(vendors, '*', 'models', '*.json'))):
        with open(path, encoding='utf-8') as f:
            model = json.load(f)
        if model.get('technology') != 'fff':
            continue
        for variant in model['variants']:
            printers += 1
            check_printer('%s#%s' % (os.path.relpath(path, vendors), variant['id']), model, variant, sources,
                          found, flavors)
    filaments = 0
    for path in sorted(glob.glob(os.path.join(vendors, '*', 'filaments', '*.json'))):
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
        filaments += 1
        check_filament(os.path.relpath(path, vendors), doc, sources, found)

    # --- the firmware names: one name of a program must always be the same firmware of the pack ---
    by_original = collections.defaultdict(set)
    for (kind, original, got), n in flavors.items():
        by_original[(kind, original)].add(got)
    for (kind, original), got in sorted(by_original.items()):
        if len(got) > 1:
            found['one firmware of the original, several in the pack (%s)' % kind].append(
                '%s -> %s' % (original, ', '.join(sorted(got))))

    counts = {'fff variants': printers, 'filaments': filaments}
    counts.update((kind, len(items)) for kind, items in sorted(found.items()))
    print(json.dumps(counts))
    failing = {kind: items for kind, items in sorted(found.items()) if not kind.startswith(PASSING)}
    for kind, items in failing.items():
        print('%s: %d' % (kind, len(items)))
        for item in items[:40]:
            print('    ' + item)
    # Problems of the originals themselves that the programs log (a parent that is not there, a name twice).
    for problem in sorted(set(problems))[:20]:
        print('note: ' + problem)
    if len(sys.argv) > 5:
        with open(sys.argv[5], 'w', encoding='utf-8') as f:
            json.dump({'counts': counts, 'firmware': {' | '.join(k): n for k, n in sorted(flavors.items())},
                       'differences': failing, 'notes': sorted(set(problems))}, f, indent=1, ensure_ascii=False)
    differences = sum(len(items) for items in failing.values())
    print('%d differences from the originals' % differences)
    sys.exit(1 if differences else 0)


if __name__ == '__main__':
    main()
