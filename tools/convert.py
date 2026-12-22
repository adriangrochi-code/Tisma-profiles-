#!/usr/bin/env python3
"""Converts vendor bundles (PrusaSlicer INI format) and the UVtools resin printer profiles into a Tisma profile pack
(docs/FORMAT.md).

The bundles are the folder that tools/fetch_sources.py builds from the original programs (owner's rule, 2026-12-16:
the original slicers' profiles for every model and brand, not the copies in Tisma Slicer's repository): PrusaSlicer's
official vendor bundles as they are, and the profiles of OrcaSlicer, Creality Print, Elegoo Slicer, Cura and the
manufacturers' own slicers put into that format by Tisma Slicer's conversion tools. The start and end G-code and the
values of their variables do not go through that format change: they are read here from the original files
(tools/upstream.py), and tools/check_gcode_sources.py reads them again on its own and compares.

Each profile keeps every value of its source (inheritance resolved) under "original", and the values the engine
understands, under its own keys (the engine's docs/CONFIG.md), under "profile.settings".

Usage: convert.py <bundles dir> <out dir> [--source-commit SHA] [--uvtools DIR --uvtools-commit SHA]
                  [--upstream REPOSITORY=DIR ...] [--bundle-origins bundles.json]
"""

import argparse
import collections
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree

import gcode_variables
import cura_platform
import translation
import upstream
from translation import FILAMENT_VARIABLES, clean_num, first_text, fix_point, flag, num, pct_or_abs

FORMAT_VERSION = 2


# ---------------------------------------------------------------------------------------------------------------------
# Bundles

# INI_SPACE
#   The characters the program's bundle reader trims from the ends of a line, a key and a value: boost read_ini uses
#   std::isspace on single bytes, which is these six and nothing else. Python's own strip() also takes Unicode
#   spaces (U+00A0, U+2029...), so it must not be used on a value: Creality Print's CR-10 and Ender-3 V2 end G-code
#   ends in U+2029, which the programs keep.
INI_SPACE = ' \t\n\v\f\r'


def parse_ini(path):
    """[(kind, name, {key: value})] in file order; kind is 'vendor' for the [vendor] section. Values are the text
    after "=", trimmed of INI_SPACE only, byte for byte otherwise."""
    out = []
    current = None
    with open(path, encoding='utf-8', newline='') as f:  # newline='': no line-ending translation inside a line
        for line in f.read().split('\n'):
            line = line.strip(INI_SPACE)
            if not line or line.startswith('#'):
                continue
            m = re.match(r'\[([^:\]]+)(?::(.*))?\]\s*$', line)
            if m:
                current = {}
                out.append((m.group(1).strip(INI_SPACE), (m.group(2) or '').strip(INI_SPACE), current))
                continue
            if current is None or '=' not in line:
                continue
            k, v = line.split('=', 1)
            current[k.strip(INI_SPACE)] = v.strip(INI_SPACE)
    return out


class Bundle:
    def __init__(self, path):
        self.path = path
        self.id = os.path.splitext(os.path.basename(path))[0]
        self.vendor = {}
        self.models = collections.OrderedDict()
        self.sections = collections.OrderedDict()
        for kind, name, values in parse_ini(path):
            if kind == 'vendor':
                self.vendor = values
            elif kind == 'printer_model':
                self.models[name] = values
            else:
                self.sections.setdefault((kind, name), values)

    def flat(self, kind, name, fallback, depth=0):
        values = self.sections.get((kind, name))
        if values is None and fallback is not None:
            values = fallback.get((kind, name))
        if values is None and kind == 'filament' and name.endswith(' @Template'):
            values = self.sections.get((kind, name[:-len(' @Template')]))
        if values is None:
            raise KeyError('%s "%s" not found' % (kind, name))
        out = {}
        parents = values.get('inherits', '')
        if parents and depth < 30:
            for parent in [x.strip().strip('"') for x in parents.split(';') if x.strip()]:
                out.update(self.flat(kind, parent, fallback, depth + 1))
        out.update(values)
        out.pop('inherits', None)
        return out

    def defined_in(self, kind, name, key, fallback, depth=0):
        """The name of the section that sets a key for a resolved section (the same order as flat())."""
        values = self.sections.get((kind, name))
        if values is None and fallback is not None:
            values = fallback.get((kind, name))
        if values is None:
            return None
        if key in values:
            return name
        found = None
        parents = values.get('inherits', '')
        if parents and depth < 30:
            for parent in [x.strip().strip('"') for x in parents.split(';') if x.strip()]:
                found = self.defined_in(kind, parent, key, fallback, depth + 1) or found
        return found


class SyntheticBundle(Bundle):
    """A bundle made from loose preset files (one preset per file, every value written, no section header)."""

    def __init__(self, bundle_id, vendor_name):
        self.path = ''
        self.id = bundle_id
        self.vendor = {'name': vendor_name}
        self.models = collections.OrderedDict()
        self.sections = collections.OrderedDict()


def read_preset(path):
    values = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\r\n')
            if not line or line.lstrip().startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    values.pop('inherits', None)  # exported presets carry every value; the parent is not part of the bundle
    return values


def uvtools_bundles(root):
    """UVtools ships resin printers (PrusaSlicer/printer/<Vendor> <Model>.ini) and generic resin print profiles
    (PrusaSlicer/sla_print/*.ini)."""
    out = collections.OrderedDict()
    pdir = os.path.join(root, 'PrusaSlicer', 'printer')
    for f in sorted(os.listdir(pdir)):
        if not f.endswith('.ini'):
            continue
        name = f[:-4]
        vendor, _, model = name.partition(' ')
        b = out.setdefault(vendor, SyntheticBundle('UVtools_' + slug(vendor), vendor))
        c = read_preset(os.path.join(pdir, f))
        c['printer_technology'] = 'SLA'
        # The resin bundles of the makers fit 'PRINTER_TECHNOLOGY_SLA' printers of their brand; UVtools does not write
        # that keyword, so its printers would only get the generic Prusa resins.
        if 'PRINTER_TECHNOLOGY_SLA' not in c.get('printer_notes', ''):
            c['printer_notes'] = c.get('printer_notes', '') + '\\nPRINTER_TECHNOLOGY_SLA'
        mid = slug(model or name)
        # printer_model stays as written (UVtools sets the one whose resin materials fit); the pack model is apart.
        c['pack_model'] = mid
        c['printer_variant'] = c.get('printer_variant') or 'default'
        m = re.search(r'FILEFORMAT_([A-Za-z0-9_.]+)', c.get('printer_notes', ''))
        if m:
            c['file_format'] = m.group(1).lower()
        b.sections[('printer', name)] = c
        b.models[mid] = {'name': name, 'technology': 'SLA', 'family': vendor, 'variants': 'default'}
    sdir = os.path.join(root, 'PrusaSlicer', 'sla_print')
    if os.path.isdir(sdir):
        b = SyntheticBundle('UVtools_Universal', 'UVtools universal resin print profiles')
        for f in sorted(os.listdir(sdir)):
            if f.endswith('.ini'):
                c = read_preset(os.path.join(sdir, f))
                c['compatible_printers'] = ''
                c['compatible_printers_condition'] = ''
                b.sections[('sla_print', f[:-4])] = c
        out['~universal'] = b
    return list(out.values())


# ---------------------------------------------------------------------------------------------------------------------
# Compatibility conditions (the boolean expressions of compatible_printers_condition / compatible_prints_condition)

TOKEN = re.compile(r'\s*(?:(?P<re>[=!]~\s*/(?:\\.|[^/])*/)|(?P<num>\d+\.?\d*(?:[eE][-+]?\d+)?)|'
                   r'(?P<str>"(?:\\.|[^"])*")|(?P<id>[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])?)|'
                   r'(?P<op>&&|\|\||==|!=|<=|>=|<|>|\(|\)|!|=))')


def split_list(value):
    sep = ';' if ';' in value and ',' not in value.replace('";"', '') else ','
    return [x.strip().strip('"') for x in value.split(sep)]


def unescape(v):
    """A value as the source program holds it: the bundle files write new lines and quotes escaped."""
    return v.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')


def lookup(config, ident):
    m = re.match(r'(\w+)\[(\d+)\]$', ident)
    if m:
        items = split_list(config.get(m.group(1), ''))
        i = int(m.group(2))
        return unescape(items[i]) if i < len(items) else ''
    if ident == 'num_extruders' and ident not in config:
        # Not a stored setting: the source programs count the extruders from nozzle_diameter.
        return str(len(split_list(config.get('nozzle_diameter', '0.4'))))
    return unescape(config.get(ident, '').strip('"'))


def as_value(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return v


def text_of(v):
    """A number setting as the source program prints it in a regular expression match (0.4, not 0.4000)."""
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else repr(v)
    return str(v)


def prints_for(c, print_configs):
    """The print entries a filament fits when its source limits it to some prints (compatible_prints, a list of
    names, or else compatible_prints_condition on the print's values), as PrusaSlicer decides it; None when it is not
    limited or the condition is not understood. print_configs: {(bundle, print entry path): (name, values)}."""
    listed = [x for x in split_list(c.get('compatible_prints', '')) if x] \
        if c.get('compatible_prints', '').strip() else []
    text = c.get('compatible_prints_condition', '').strip()
    if not listed and not text:
        return None
    cond = None if listed else compile_condition(text)
    if not listed and cond is None:
        return None
    return sorted({rel for (bid, rel), (name, pc) in print_configs.items()
                   if (name in listed if listed else cond(pc))})


def compile_condition(text):
    """A function of a config dict, or None if the expression is not understood."""
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"' and text.count('"') == 2:
        text = text[1:-1]
    if not text:
        return lambda c: True
    py = []
    pos = 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m or m.end() == pos:
            if text[pos:].strip() == '':
                break
            return None
        pos = m.end()
        if m.group('re'):
            op = m.group('re')[:2]
            rx = m.group('re')[2:].strip()[1:-1]
            if not py or not py[-1].startswith('V('):
                return None
            subject = py.pop()
            # The source programs match the whole value (boost::regex_match), where "." also takes new lines.
            py.append('%s(re.fullmatch(%r, S(%s), re.S) is not None)' % ('not ' if op == '!~' else '', rx, subject))
        elif m.group('num'):
            py.append(repr(float(m.group('num'))))
        elif m.group('str'):
            # A number written as a string ("0.2") compares with a number setting as a number.
            py.append(repr(as_value(m.group('str')[1:-1])))
        elif m.group('id'):
            word = m.group('id')
            if word in ('and', 'or', 'not'):
                py.append(' %s ' % word)
            elif word in ('true', 'false'):
                py.append(' %s ' % word.capitalize())
            else:
                py.append('V(%r)' % word)
        else:
            op = m.group('op')
            py.append({'!': ' not ', '=': '==', '&&': ' and ', '||': ' or '}.get(op, op))
    expr = ''.join(py).strip()
    try:
        code = compile(expr, '<condition>', 'eval')
    except SyntaxError:
        return None

    def run(config):
        try:
            return bool(eval(code, {'re': re, 'V': lambda k: as_value(lookup(config, k)), 'S': text_of}))
        except Exception:
            return False
    return run


# ---------------------------------------------------------------------------------------------------------------------
# Value helpers


def put(settings, group, key, value):
    if value is None:
        return
    if isinstance(value, float):
        value = clean_num(value)
    settings.setdefault(group, {})[key] = value


# =====================================================================================================================
# G-code texts of a bundle, as Tisma Slicer reads them
# =====================================================================================================================
#
# A bundle (.ini) is read line by line (boost read_ini: the value is the text after "=", trimmed) and each value goes
# through the reader of its option's type (libslic3r/Config.cpp of Tisma Slicer a6b4f62):
#   - a printer's G-code is one text (coString): unescape_string_cstyle. "\n" is a line break, "\r" a return, a
#     backslash before any other character is dropped. Quotes are not special: they stay.
#   - a filament's G-code is a list of texts, one per extruder (coStrings): unescape_strings_cstyle. The texts are
#     separated by ";"; a text in quotes is unescaped as above, a text without quotes is taken as it is up to the next
#     ";" (its "\n" stays as two characters).

def gcode_text(v):
    """A single-text G-code option of a bundle (a printer's start_gcode, end_gcode...) as the program reads it, or
    None when the bundle has none. v is the value as written in the .ini."""
    if v is None:
        return None
    return upstream.unescape_cstyle(v.strip(INI_SPACE))


def gcode_texts(v):
    """A list-of-texts G-code option of a bundle (a filament's start_filament_gcode, end_filament_gcode) as the
    program reads it: the texts, one per extruder ([] when the value is empty or None). A value the program would
    refuse (a quote that is not closed) gives the texts read up to there."""
    out, text = [], (v or '').strip(INI_SPACE)
    i, n = 0, len(text)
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
            out.append('')  # a ";" at the end: one more, empty, text
            return out


def filament_gcode_text(v):
    """The filament G-code of the first extruder (the one a single-extruder print uses), or None."""
    texts = gcode_texts(v)
    return texts[0] if texts else None


# Placeholders of the source G-code templates. Values known from the printer profile are written in; values that only
# exist while slicing get the pack's own names (docs/FORMAT.md, "Variables"); filament temperatures stay as variables
# that the filament profile fills.
RUNTIME = {('first_layer_print_min', 0): 'first_layer_min_x', ('first_layer_print_min', 1): 'first_layer_min_y',
           ('first_layer_print_max', 0): 'first_layer_max_x', ('first_layer_print_max', 1): 'first_layer_max_y',
           ('first_layer_print_size', 0): 'first_layer_size_x', ('first_layer_print_size', 1): 'first_layer_size_y',
           ('total_layer_count', None): 'layer_count', ('initial_tool', None): 'initial_tool',
           ('initial_extruder', None): 'initial_tool', ('current_extruder', None): 'initial_tool',
           ('travel_speed', None): 'travel_speed', ('layer_height', None): 'layer_height',
           ('first_layer_height', None): 'first_layer_height', ('year', None): 'year', ('month', None): 'month',
           ('day', None): 'day', ('hour', None): 'hour', ('minute', None): 'minute', ('second', None): 'second',
           ('input_filename_base', None): 'input_filename_base'}
PLACEHOLDER = re.compile(r'\[(\w+)\]|\{(\w+)(?:\[(\d+)\])?\}')

# NESTED_LEGACY
#   The old square-bracket form with the extruder in use as its index, which PrusaSlicer still reads:
#   "[first_layer_temperature[initial_extruder]]" (every Voron, Positron3D and Caribou start G-code of its bundles,
#   and Anycubic's in OrcaSlicer) and "[first_layer_temperature_[current_extruder]]" (MakerGear). The program prints
#   the value of that extruder: "PRINT_START EXTRUDER=265". Group 1 is the option, group 2 the extruder variable.
#   It has to be handled before PLACEHOLDER, which would take the inner "[initial_extruder]" on its own and leave
#   "[first_layer_temperature{initial_tool}]": text no program and no firmware understands (found by slicing with
#   the original programs, 2026-12-16: 224 printers had it).
NESTED_LEGACY = re.compile(r'\[(\w*[a-z0-9])_?\[(initial_extruder|initial_tool|current_extruder)\]\]')

# What must never be left in a converted G-code: a variable inside another one's brackets.
BROKEN_VARIABLE = re.compile(r'\[\w*[\{\[]|\{\w*\{')


def bed_box(c):
    pts = []
    for p in c.get('bed_shape', '').split(','):
        p = fix_point(p)
        if 'x' in p:
            x, y = num(p.split('x')[0]), num(p.split('x')[1])
            if x is not None and y is not None:
                pts.append((x, y))
    if not pts:
        return None
    lo = (min(p[0] for p in pts), min(p[1] for p in pts))
    hi = (max(p[0] for p in pts), max(p[1] for p in pts))
    return {'print_bed_min': lo, 'print_bed_max': hi, 'print_bed_size': (hi[0] - lo[0], hi[1] - lo[1])}


def engine_gcode(text, c):
    """(G-code for the engine, None) or (None, reason) when the template needs the source program's macro language
    or a value the pack cannot give."""
    box = bed_box(c) or {}
    missing = []

    def repl(m):
        name = m.group(1) or m.group(2)
        index = int(m.group(3)) if m.group(3) is not None else None
        if name in FILAMENT_VARIABLES:
            return '{%s}' % name
        key = (name, index if (name, index) in RUNTIME else None)
        if (name, index) in RUNTIME or key in RUNTIME:
            return '{%s}' % RUNTIME.get((name, index), RUNTIME.get(key))
        if name in box:
            v = box[name][index or 0]
            return str(clean_num(v))
        if name in c and name not in ('start_gcode', 'end_gcode'):
            # A list option written without an index ("[machine_max_acceleration_travel]", 2500,2500 in the Prusa
            # MINI: normal and stealth) is its element for the extruder in use, the first here, as the program
            # prints it (PlaceholderParser, legacy_variable_expansion). The whole list would give "M204 T2500,2500".
            # PrusaSlicer's list types are the plurals: coFloats, coInts, coStrings, coBools, coFloatsOrPercents...
            is_list = OPTION_TYPES.get(name, '').endswith('s')
            items = split_list(c[name]) if index is not None or is_list else [c[name].strip('"')]
            if index is None or index < len(items):
                return items[index or 0]
        if name.isdigit():
            return m.group(0)
        missing.append(name)
        return m.group(0)
    def nested(m):
        # The option of the extruder in use: a filament variable stays a variable that the filament in use fills;
        # a list option of the printer is its first element (one extruder in use, the first, as in repl).
        name = m.group(1)
        if name in FILAMENT_VARIABLES:
            return '{%s}' % name
        if name in c and OPTION_TYPES.get(name, '').endswith('s'):
            items = split_list(c[name])
            if items:
                return items[0]
        missing.append(name)
        return m.group(0)
    out = PLACEHOLDER.sub(repl, NESTED_LEGACY.sub(nested, text))
    rest = PLACEHOLDER.sub('', out)
    if '{' in rest or BROKEN_VARIABLE.search(out):
        return None, 'macros'
    if missing:
        return None, 'unknown: ' + ', '.join(sorted(set(missing)))
    return out, None


# ---------------------------------------------------------------------------------------------------------------------
# The printer's own custom G-code, as its source program has it (docs/FORMAT.md, "G-code de la máquina")

class Sources:
    """The checkouts of the programs that Tisma Slicer converted its bundles from, by repository."""

    def __init__(self, specs):
        self.repos = {}
        for spec in specs or []:
            url, _, folder = spec.partition('=')
            commit = ''
            try:
                commit = subprocess.run(['git', '-C', folder, 'rev-parse', 'HEAD'], capture_output=True,
                                        text=True, check=True).stdout.strip()
            except (OSError, subprocess.CalledProcessError):
                pass
            self.repos[url.rstrip('/')] = (folder, commit)
        self.cache = {}
        self.bases = {}
        self.kinds = {}
        self.excluding = {}  # repository -> exclude_object's default (excludes_objects_by_default)
        self.names = {}  # (repository, preset name in the source program) -> printer entry path
        self.matched = set()  # bundles with printers that the source program has
        self.unmatched = set()  # bundles with printers that it has not (made by hand from it, like the belt ones)

    def presets(self, bundle, kind):
        """The source program's "process" or "filament" presets of an OrcaSlicer-style bundle, or None."""
        base = self.bases.get(bundle.path)
        if base is None:
            return None
        if (base, kind) not in self.kinds:
            library = os.path.join(os.path.dirname(base), 'OrcaFilamentLibrary')
            self.kinds[(base, kind)] = upstream.OrcaVendor(base, (library,) if kind == 'filament' else (), kind=kind)
        return self.kinds[(base, kind)]

    def of(self, bundle, stats):
        """(dialect, repository, commit, reader) of a bundle converted from another program, or None. The reader is
        None when the checkout is missing or at another commit than the one the bundle was made from."""
        if not bundle.path or bundle.path in self.cache:
            return self.cache.get(bundle.path)
        src = upstream.bundle_source(bundle.path)
        out = None
        if src:
            program, repo, folder, commit = src
            dialect = upstream.DIALECTS.get(repo)
            reader = None
            have = self.repos.get(repo)
            if dialect is None:
                stats['bundles from a program the pack does not read (%s)' % program] += 1
            elif have and (not commit or have[1] == commit):
                if dialect == 'cura':
                    reader = upstream.CuraDefinitions(os.path.join(have[0], os.path.dirname(folder)))
                else:
                    reader = upstream.OrcaVendor(os.path.join(have[0], folder))
                    self.bases[bundle.path] = os.path.join(have[0], folder)
            else:
                stats['bundles without their source checkout (%s)' % dialect] += 1
            out = (dialect, repo, commit, reader)
        self.cache[bundle.path] = out
        return out


# The printer G-code defaults of Tisma Slicer (PrusaSlicer's PrintConfig.cpp, --prusa-config): what the program uses
# when no section of a printer's inheritance sets the key (gCreate gMax 1.5XT Plus: no start or end G-code).
PRUSA_GCODE_DEFAULTS = {}


def bundle_gcode(b, kind, name, c, everything, keys):
    """The G-code block of a section, from the bundle itself (its keys as the bundle writes them). A printer key that no
    section sets takes the program's default (PRUSA_GCODE_DEFAULTS), with "PrintConfig.cpp" as its origin."""
    templates, source_keys, origin = {}, {}, {}
    for k, neutral in keys.items():
        text = gcode_text(c.get(k)) if kind == 'printer' else filament_gcode_text(c.get(k))
        if text:
            templates[neutral] = text
            source_keys[neutral] = k
            origin[neutral] = b.defined_in(kind, name, k, everything)
        elif kind == 'printer' and k not in c and PRUSA_GCODE_DEFAULTS.get(k):
            templates[neutral] = gcode_text(PRUSA_GCODE_DEFAULTS[k])
            source_keys[neutral] = k
            origin[neutral] = 'PrintConfig.cpp'
    return templates, source_keys, origin


PRINTER_KEYS = {k: v for k, v in upstream.PRUSA_KEYS.items() if not v.startswith('filament_')}
FILAMENT_KEYS = {k: v for k, v in upstream.PRUSA_KEYS.items() if v.startswith('filament_')}


# Cura's machine_gcode_flavor for Marlin, without saying which (fdmprinter.def.json).
CURA_MARLIN = 'RepRap (Marlin/Sprinter)'

# PROGRAM_DEFAULT_FLAVOR
#   What: the firmware (gcode_flavor) a program uses for a printer whose profile states none, by the pack's dialect
#         of the program: the default of the option in its PrintConfig.cpp, in the program's own value name.
#           prusaslicer    gcfRepRapSprinter  "reprap"   Tisma Slicer a6b4f62
#           orcaslicer...  gcfMarlinLegacy    "marlin"   OrcaSlicer 1d577ea, Creality Print 59ae8cb, Elegoo Slicer
#                                                        2d507e3 and the manufacturers' slicers of sources.json
#   Why:  four printers state none (OrcaSlicer's and Elegoo Slicer's M3D Enabler, Print4Taste's mycusini 2.0) and
#         were written without machine.flavor, leaving the choice to the engine's own default.
#   Effect: machine.flavor is the program's default, translated as any other (translation.FLAVORS), and the printer
#         entry lists "machine.flavor" in from_program_default.
PROGRAM_DEFAULT_FLAVOR = {'prusaslicer': 'reprap', 'orcaslicer': 'marlin', 'crealityprint': 'marlin',
                          'elegooslicer': 'marlin'}

# Printers whose bundle section has another name than its preset in the source program: (bundle, section) -> preset.
# Tisma Slicer's tools/profiles/make_belt_profiles.py builds the CR-30 PrintMill from Creality Print's
# "Creality CR-30 0.4 nozzle".
SOURCE_PRESET_NAMES = {('Belt_Creality', 'Creality CR-30 PrintMill 0.4 nozzle'): 'Creality CR-30 0.4 nozzle'}


# Printers whose source preset has a G-code that is not the machine's, given the G-code of a sibling preset in the
# manufacturer's own slicer instead (owner's decision, recorded in the block's source.decision).
# (bundle, section) -> (repository, vendor folder, preset, decision)
GCODE_FROM_SIBLING = {
    ('Orca_Snapmaker', 'Snapmaker U1 (0.4+0.6 nozzle)'): (
        'https://github.com/Snapmaker/OrcaSlicer', 'Snapmaker', 'Snapmaker U1 (0.4 nozzle)',
        "owner, 2026-11-16: OrcaSlicer's 0.4+0.6 preset defines no G-code of its own and gets a generic toolchanger "
        "one (PRINT_START with temperatures, PRINT_END), without the U1's checks, nozzle cleaning and bed mesh; "
        "Snapmaker Orca has no 0.4+0.6 preset; the G-code of its U1 0.4 nozzle preset is used"),
}


# LEFT_OUT_NO_PRINT
#   Printers left out because their own original bundle has no print profile that fits them: the program can only
#   offer its built-in default print for them, which the pack does not have, so they could not be sliced.
#   (bundle, the bundle's config_version, printer section) -> what the bundle says. The version is part of the key
#   on purpose: with another version of the bundle the printer comes back, and tools/check_pack.py fails again if it
#   still has no print. Not an owner's decision: reported in HANDOFF.md for the owner to confirm.
LEFT_OUT_NO_PRINT = {
    ('Caribou', '0.7.0', 'Caribou IDEX %s 0.35 nozzle' % mode): (
        "Caribou.ini 0.7.0 (PrusaSlicer-settings-non-prusa-fff): its default_print_profile, '0.20mm QUALITY 0.35mm "
        "nozzle @Caribou', is not in the bundle, and no print of the bundle accepts a 0.35 mm nozzle on the IDEX "
        "(their conditions ask for another nozzle or for one extruder)")
    for mode in ('Standard', 'Duplicate', 'Mirror')
}


# Printers left out of the pack (owner's decision): their source G-code cannot run and no source gives a correct one.
# (bundle, section) -> decision. A model left without printers goes too.
LEFT_OUT_PRINTERS = {
    ('Cura_Velleman', 'Vertex K8600 0.35 nozzle'): (
        "owner, 2026-11-17: Cura's vertex_nano_k8600.def.json writes its start and end G-code on one line after ';' "
        "since it was added (949d62f, 2019), so nothing of it runs; no version has the line breaks"),
}


def leave_out_printers(b, stats):
    """Takes the LEFT_OUT_PRINTERS and the LEFT_OUT_NO_PRINT of a bundle out of it, with the models they leave without
    printers.

    b      the bundle (its sections and models are changed in place).
    stats  counter that receives how many printers went, by reason."""
    gone = [n for (bid, n) in LEFT_OUT_PRINTERS if bid == b.id and ('printer', n) in b.sections]
    for name in gone:
        del b.sections[('printer', name)]
        stats["printer left out (owner's decision)"] += 1
    unusable = [n for (bid, version, n) in LEFT_OUT_NO_PRINT
                if bid == b.id and version == b.vendor.get('config_version') and ('printer', n) in b.sections]
    for name in unusable:
        del b.sections[('printer', name)]
        stats['printer left out (its bundle has no print profile for it)'] += 1
    gone += unusable
    if gone:
        used = {v.get('printer_model') for (kind, n), v in b.sections.items() if kind == 'printer'}
        for mid in [m for m in b.models if m not in used]:
            del b.models[mid]


# Printers whose bundle defines no bed (bed_shape) in any section of their inheritance, so Tisma Slicer would use its
# 200 x 200 default: the bed of the manufacturer's slicer instead (owner's decision, recorded in the printer entry's
# source_decisions). (bundle, printer_model) -> (repository, vendor folder, preset, decision)
BED_FROM_SOURCE = {
    ('Creality', 'CR20'): (
        'https://github.com/CrealityOfficial/CrealityPrint', 'Creality', 'Creality CR-20 Pro 0.4 nozzle',
        "owner, 2026-11-17: the PrusaSlicer bundle sets no bed_shape for the CR-20; Creality Print has the CR-20 "
        "only as the CR-20 Pro, the same 220 x 220 bed as OrcaSlicer and Cura (creality_cr20.def.json)"),
    ('Creality', 'CR20PRO'): (
        'https://github.com/CrealityOfficial/CrealityPrint', 'Creality', 'Creality CR-20 Pro 0.4 nozzle',
        "owner, 2026-11-17: the PrusaSlicer bundle sets no bed_shape for the CR-20 Pro; the bed of Creality Print's "
        "preset, the same as OrcaSlicer and Cura"),
}


def bed_from_source(b, c, sources):
    """(bed_shape text, record) for a BED_FROM_SOURCE printer without a bed, or None."""
    rule = BED_FROM_SOURCE.get((b.id, c.get('printer_model')))
    if not rule or c.get('bed_shape'):
        return None
    repo, vendor, preset, decision = rule
    have = sources.repos.get(repo)
    if not have:
        return None
    reader = upstream.OrcaVendor(os.path.join(have[0], 'resources', 'profiles', vendor), kind='machine')
    key = reader.find(preset)
    area = reader.resolve(key)[0].get('printable_area') if key else None
    if not area:
        return None
    text = ','.join(area) if isinstance(area, list) else area
    return text, {'repository': repo, 'commit': have[1], 'preset': preset, 'key': 'printable_area',
                  'value': text, 'decision': decision}


def sibling_gcode(b, name, sources, stats):
    """The G-code block of a printer given its sibling's (GCODE_FROM_SIBLING), or None."""
    rule = GCODE_FROM_SIBLING.get((b.id, name))
    if not rule:
        return None
    repo, vendor, preset, decision = rule
    have = sources.repos.get(repo)
    if not have:
        return None
    block = upstream.orca_machine_gcode(upstream.OrcaVendor(os.path.join(have[0], 'resources', 'profiles', vendor)),
                                        preset)
    if not block or not block['templates']:
        return None
    stats['printer G-code from a sibling preset (owner\'s decision)'] += 1
    return {'dialect': upstream.DIALECTS[repo], 'origin': 'source_program',
            'source': {'repository': repo, 'commit': have[1], 'preset': block['preset'], 'decision': decision},
            'templates': {k: v for k, v in block['templates'].items() if v},
            'keys': {k: v for k, v in block['keys'].items() if block['templates'].get(k)},
            'from': {k: v for k, v in block['from'].items() if block['templates'].get(k)},
            'relative_extrusion': block['relative_extrusion']}


# =====================================================================================================================
# G-code of the same machine from another source (owner's decision)
# =====================================================================================================================
#
# GCODE_FROM_CURA_DEFINITION
#   What: printers of a PrusaSlicer-format bundle whose start G-code does not fit the machine, given the whole G-code
#         block (start and end) of UltiMaker Cura's own definition of the same machine instead.
#   Key:  (bundle id, printer_model of the bundle section) -> (Cura definition id, decision text).
#   Why:  Geeetech.ini shares one start G-code among all its printers; its purge line runs from Y20 to Y200, longer
#         than the bed of its small printers (E180: 130 mm deep). Cura defines each of these machines with a purge
#         line that fits its bed (E180: Y10 to Y120), on the same bed size as the bundle.
#   Effect: the block is Cura's (dialect "cura", origin "source_program", source.decision), the rest of the printer
#         (bed, limits, retraction, variants) stays the bundle's. A printer that is not in the Cura checkout keeps
#         the bundle's G-code.
#   Overdoing it: only for machines whose Cura definition describes the same printer and bed; a definition of another
#         machine would give it a wrong G-code. check_gcode_sources compares the block with Cura's text.
GEEETECH_PURGE_DECISION = (
    "owner, 2026-12-11: Geeetech.ini's shared start G-code draws its purge line to Y200, past the bed of this "
    "printer; Cura's definition of the same machine has a purge line that fits its bed")
GCODE_FROM_CURA_DEFINITION = {
    ('Geeetech', 'E180'): ('geeetech_E180', GEEETECH_PURGE_DECISION),
    ('Geeetech', 'GiantArmD200'): ('geeetech_GiantArmD200', GEEETECH_PURGE_DECISION),
    ('Geeetech', 'MeCreator'): ('geeetech_MeCreator', GEEETECH_PURGE_DECISION),
    ('Geeetech', 'MeCreator2'): ('geeetech_MeCreator2', GEEETECH_PURGE_DECISION),
    ('Geeetech', 'MeDucer'): ('geeetech_MeDucer', GEEETECH_PURGE_DECISION),
}
CURA_REPOSITORY = 'https://github.com/Ultimaker/Cura'
_cura_readers = {}  # Cura checkout folder -> upstream.CuraDefinitions (read once per run)


def cura_definition_gcode(b, c, rel, sources, stats):
    """The G-code block of a GCODE_FROM_CURA_DEFINITION printer, from Cura's definition of the same machine.

    b       -- the bundle (its id selects the rule)
    c       -- the printer's resolved section (its printer_model selects the rule)
    rel     -- the bundle's relative extrusion (use_relative_e_distances), used when Cura's definition does not say
    sources -- the checkouts of the source programs (--upstream); Cura's must be given
    stats   -- counters of the conversion

    Returns the block (as printer_gcode builds it for a Cura printer, with source.decision), or None when the printer
    has no rule, the Cura checkout is missing or the definition is not in it."""
    rule = GCODE_FROM_CURA_DEFINITION.get((b.id, c.get('printer_model')))
    have = sources.repos.get(CURA_REPOSITORY)
    if not rule or not have:
        return None
    definition, decision = rule
    if have[0] not in _cura_readers:
        _cura_readers[have[0]] = upstream.CuraDefinitions(os.path.join(have[0], 'resources'))
    block = upstream.cura_machine_gcode(_cura_readers[have[0]], definition)
    if not block or not block['templates'].get('start'):
        return None
    stats["printer G-code from Cura's definition of the same machine (owner's decision)"] += 1
    out = {'dialect': 'cura', 'origin': 'source_program',
           'source': {'repository': CURA_REPOSITORY, 'commit': have[1], 'preset': block['preset'],
                      'decision': decision},
           'templates': {k: v for k, v in block['templates'].items() if v},
           'relative_extrusion': rel if block['relative_extrusion'] is None else block['relative_extrusion']}
    out['keys'] = {k: v for k, v in block['keys'].items() if k in out['templates']}
    out['from'] = {k: v for k, v in block['from'].items() if k in out['templates']}
    # The machine's flavor stays the bundle's: Cura's (block['flavor']) is not passed on.
    for k in ('expressions', 'evaluated'):
        if block.get(k):
            out[k] = block[k]
    return out


# --- G-code keys from a sibling section of the same bundle ---
#
# GCODE_KEY_FROM_SECTION
#   What: printers of a PrusaSlicer-format bundle that set no value for a G-code key anywhere in their inheritance,
#         given that key from a sibling section of the same bundle instead of Tisma Slicer's default.
#   Key:  (bundle id, printer_model) -> {bundle key: (section, decision text)}.
#   Why:  gCreate.ini gives no end_gcode to the gMax 2 Pro and gMax 2 Dual 2in1; PrusaSlicer's default end G-code
#         ("M104 S0", "G28 X0", "M84") leaves the heated bed on. The bundle's gMax 2 section has an end G-code for the
#         same frame that turns hotend and bed off.
#   Effect: the key's text is the section's (block "from" names that section; source.decision records why). A printer
#         that sets the key itself keeps its own.
#   Now:  EMPTY. Owner, 2026-12-16 (confirmed in the pack session): «Usa los gcodes originales sin importar lo
#         demás hagamos que todo funcione como la definición de fábrica de cada máquina». The gCreate gMax 2 Pro and
#         gMax 2 Dual 2in1 had, from 2026-12-11, the end G-code of the bundle's gMax 2 so the bed was turned off;
#         they are back to what PrusaSlicer itself prints for them, its default end G-code ("M104 S0", "G28 X0",
#         "M84"), which does not turn the heated bed off. tools/audit_gcode_safety.py reports them. The mechanism
#         stays for a future owner's decision.
GCODE_KEY_FROM_SECTION = {}


def section_gcode_keys(b, c, everything, templates, keys, origin, stats):
    """Applies GCODE_KEY_FROM_SECTION to a bundle printer's G-code (templates, keys and origin, changed in place).

    Returns the decisions applied (a list of texts, empty when none)."""
    decisions = []
    for key, (section, decision) in GCODE_KEY_FROM_SECTION.get((b.id, c.get('printer_model')), {}).items():
        if key in c:
            continue  # the printer sets it itself
        text = gcode_text(b.flat('printer', section, everything).get(key))
        if not text:
            continue
        neutral = PRINTER_KEYS[key]
        templates[neutral], keys[neutral] = text, key
        origin[neutral] = b.defined_in('printer', section, key, everything)
        decisions.append(decision)
        stats["printer G-code key from a sibling section (owner's decision)"] += 1
    return decisions


def printer_gcode(b, name, c, everything, sources, stats, filament_names=frozenset()):
    """The printer's G-code block: from the source program when the bundle was converted from another one and its
    checkout is given, else from the bundle."""
    sibling = sibling_gcode(b, name, sources, stats)
    if sibling is not None:
        return sibling
    other = cura_definition_gcode(b, c, flag(c['use_relative_e_distances']) if 'use_relative_e_distances' in c
                                  else None, sources, stats)
    if other is not None:
        return other
    src = sources.of(b, stats)
    rel = flag(c['use_relative_e_distances']) if 'use_relative_e_distances' in c else None
    if src and src[3] is not None:
        dialect, repo, commit, reader = src
        if dialect == 'cura':
            m = re.search(r'CURA_DEFINITION_(\S+?)(?:\\n|$)', c.get('printer_notes', ''))
            block = upstream.cura_machine_gcode(reader, m.group(1)) if m else None
        else:
            block = upstream.orca_machine_gcode(reader, SOURCE_PRESET_NAMES.get((b.id, name), name))
        if block is not None and block['templates'] and not block.get('expressions', {}).get('start'):
            stats['printer G-code from the source program (%s)' % dialect] += 1
            out = {'dialect': dialect, 'origin': 'source_program',
                   'source': {'repository': repo, 'commit': commit, 'preset': block['preset']},
                   'templates': {k: v for k, v in block['templates'].items() if v},
                   'keys': block['keys'], 'from': block['from'],
                   'relative_extrusion': rel if block['relative_extrusion'] is None else block['relative_extrusion']}
            out['keys'] = {k: v for k, v in out['keys'].items() if k in out['templates']}
            out['from'] = {k: v for k, v in out['from'].items() if k in out['templates']}
            for k in ('expressions', 'evaluated', 'values', 'flavor'):
                if block.get(k):
                    out[k] = block[k]  # flavor: only read by the caller, not written
            if block.get('decision'):
                out['source']['decision'] = '; '.join('%s: %s' % kv for kv in sorted(block['decision'].items()))
            return out
        stats['printer G-code from the bundle: not in the source program (%s)' % dialect] += 1
    templates, keys, origin = bundle_gcode(b, 'printer', name, c, everything, PRINTER_KEYS)
    decisions = section_gcode_keys(b, c, everything, templates, keys, origin, stats)
    out = {'dialect': 'prusaslicer', 'origin': 'converted_bundle' if src else 'bundle',
           'source': {'bundle': b.id, 'section': name}, 'templates': templates, 'keys': keys, 'from': origin,
           'relative_extrusion': rel}
    if decisions:
        out['source']['decision'] = '; '.join(decisions)
    if src:
        # The program the bundle was converted from (its dialect, when the pack reads it), and its repository.
        out['source'].update({'program': src[0], 'repository': src[1], 'commit': src[2]})
    # The variables of its own G-code and of the filaments' G-code, which runs with the printer's values too.
    values = bundle_values(templates, c, template_names(templates) | filament_names)
    if values:
        out['values'] = values
    stats['printer G-code from the bundle (%s)' % ('converted by Tisma Slicer' if src else 'PrusaSlicer format')] += 1
    return out


def template_names(templates):
    names = set()
    for t in templates.values():
        for text in (t if isinstance(t, list) else [t]):
            if text:
                names.update(n for n, local in gcode_variables.variables(text) if not local)
    return names


VALUE_NAMES = {}  # dialect -> {option: {source value: PrusaSlicer value}} (upstream.value_names)
OPTION_TYPES = {}  # PrusaSlicer's type of each key (its PrintConfig.cpp), when given (--prusa-config)


def bundle_values(templates, c, names=None):
    """The section's values of the variables that its G-code uses, for a PrusaSlicer-format bundle, typed as
    PrusaSlicer holds them (yes/no, numbers, lists; translation.typed); as text when the type is not known."""
    names = template_names(templates) if names is None else names
    return {k: translation.typed(c[k], OPTION_TYPES.get(k, ''))
            for k in sorted(names) if k in c and not k.endswith('_gcode')}


def source_filament_gcode(src, found, values):
    """The G-code block of a filament from the source program's preset (OrcaSlicer family), or None."""
    templates, keys = {}, {}
    for key, neutral in (('filament_start_gcode', 'filament_start'), ('filament_end_gcode', 'filament_end')):
        v = values.get(key)
        if isinstance(v, list):
            v = v[0] if v else ''
        if isinstance(v, str) and v.strip():
            templates[neutral] = v
            keys[neutral] = key
    if not templates:
        return None
    for old, new in upstream.LEGACY_RENAMES.get(src[0], {}).get('filament_start_gcode', []):
        if 'filament_start' in templates and old in templates['filament_start']:
            # As the program rewrites an old name when it loads the preset.
            templates['filament_start'] = templates['filament_start'].replace(old, new)
    return {'dialect': src[0], 'origin': 'source_program',
            'source': {'repository': src[1], 'commit': src[2], 'preset': found[0]}, 'templates': templates,
            'keys': keys}


def filament_gcode(b, name, c, everything, sources, stats):
    templates, keys, origin = bundle_gcode(b, 'filament', name, c, everything, FILAMENT_KEYS)
    if not templates:
        return None
    src = sources.of(b, stats)
    return {'dialect': 'prusaslicer', 'origin': 'converted_bundle' if src else 'bundle',
            'source': {'bundle': b.id, 'section': name}, 'templates': templates, 'keys': keys, 'from': origin}


def engine_texts(block, c):
    """The start and end G-code to convert for the engine (profile.settings), in the bundle's names: the source
    program's text with its variables renamed as Tisma Slicer does, or the bundle's own text."""
    if block['origin'] != 'source_program' or block['dialect'] == 'cura':
        return {k: gcode_text(c[k]) for k in ('start_gcode', 'end_gcode') if c.get(k)}
    return {k: upstream.to_prusa_names(block['templates'][n]) for k, n in (('start_gcode', 'start'),
                                                                         ('end_gcode', 'end'))
            if block['templates'].get(n)}


# ---------------------------------------------------------------------------------------------------------------------
# Mapping to engine keys (docs/CONFIG.md of the engine). Each function returns (settings, used source keys).

# PrusaSlicer names of the machine options that the OrcaSlicer family names otherwise (besides ORCA_TO_PRUSA).
MACHINE_RENAMES = {'machine_max_feedrate_' + a: 'machine_max_speed_' + a for a in 'xyze'}
# Options Tisma Slicer's converter knows but does not fill from an OrcaSlicer preset (it keeps only the scarf seam's
# start height): from the source by name, as the ones it does not know.
NOT_CONVERTED = {'scarf_seam_placement', 'scarf_seam_entire_loop', 'scarf_seam_length',
                 'scarf_seam_on_inner_perimeters', 'reduce_infill_retraction'}


_TISMA = {}


def tisma_module(path):
    """(module, option types) of Tisma Slicer's converter at path, loaded once."""
    if path not in _TISMA:
        import importlib.util
        spec = importlib.util.spec_from_file_location('tisma_convert_orca_profiles', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        root = os.path.abspath(os.path.join(os.path.dirname(path), '..', '..'))
        _TISMA[path] = (module, module.tisma_option_types(root))
    return _TISMA[path]


def tisma_converter(path, profiles):
    """Tisma Slicer's converter (path: its tools/profiles/convert_orca_profiles.py) for the source program whose
    resources/profiles is profiles, with that program's option defaults."""
    module, types = tisma_module(path)
    if (path, profiles) not in _TISMA:
        _TISMA[(path, profiles)] = module.Converter(types, module.orca_option_defaults(profiles))
    return _TISMA[(path, profiles)]


def converter_plates(path):
    """The bed temperature per plate type of the OrcaSlicer family, as Tisma Slicer's converter (path) knows it, for
    the dialect tables' plate_temperature rule (spec PF14): {plates: {plate: [bed key, first layer key]}, select: the
    keys that name the plate, in order, index: the plate names by number, order: the keys to try when none does}."""
    if not path:
        return None
    module = tisma_module(path)[0]
    return {'plates': {plate: list(keys) for plate, keys in module.PLATE_TEMPS.items()},
            'select': ['curr_bed_type', 'default_bed_type'], 'index': list(module.BED_TYPES),
            'order': list(module.PLATE_ORDER)}


def converter_renames(path):
    """{OrcaSlicer key: (PrusaSlicer key, extra fields)} of Tisma Slicer's converter (path), for the dialect tables:
    its renames, with its value renames of the patterns and the seam; an acceleration, which may be "N%" of the default
    acceleration there, with percent_of "acceleration.default" (spec PF13). None without it."""
    if not path:
        return None
    module = tisma_module(path)[0]
    pattern = {k: v for k, v in module.INFILL.items() if k != v}
    values = {'fill_pattern': pattern, 'top_fill_pattern': pattern, 'bottom_fill_pattern': pattern,
              'seam_position': dict(module.SEAM)}
    out = {}
    for orca, prusa in module.RENAMED.items():
        if prusa in module.ACCELERATIONS:
            out[orca] = (prusa, {'percent_of': 'acceleration.default'})
            continue
        out[orca] = (prusa, {'prusaslicer_values': values[prusa]} if values.get(prusa) else {})
    return out


def tisma_merge_key(path, kind, src, presets):
    """converted(values, printers) for upstream.merged_compatible: the values as Tisma Slicer's converter (path) writes
    them for a preset of the source program src, the nozzle being the first printer's, as it does. None without it."""
    if not path:
        return None
    conv = tisma_converter(path, os.path.dirname(presets.folder))
    machines = upstream.OrcaVendor(presets.folder, kind='machine')
    nozzles = {}

    def nozzle(printer):
        if printer not in nozzles:
            try:
                v = machines.resolve(printer)[0].get('nozzle_diameter', ['0.4'])
                nozzles[printer] = float((v[0] if isinstance(v, list) else v) or 0.4)
            except (KeyError, ValueError):
                nozzles[printer] = None
        return nozzles[printer]

    def converted(values, printers):
        known = [nozzle(p) for p in printers if nozzle(p)]
        return conv.convert(kind, dict(values), known[0] if known else 0.4)
    return converted


def add_source_prints(deferred, sources, everything, merged_lists, tisma_converter, stats):
    """The print presets of an OrcaSlicer-family source program for printers of the pack that Tisma Slicer's bundle
    lacks, neither kept nor merged into a preset it keeps (upstream.merged_groups), for printers of that bundle:
    converted by Tisma Slicer's own converter (tisma_converter) and added to the bundle as sections. A name the
    pack has is not added. Fills merged_lists for the prints. {(bundle, 'print', name): provenance}."""
    out = {}
    if not tisma_converter:
        return out
    taken = {name for (kind, name) in everything if kind == 'print'}
    for b, vendor, printers, vdir, lic, origin in deferred:
        src = sources.of(b, stats)
        if not src or src[0] not in ('orcaslicer', 'crealityprint', 'elegooslicer') or \
                b.path not in sources.matched:
            continue
        presets = sources.presets(b, 'process')
        if presets is None:
            continue
        own = {rel for _, rel, _ in printers}  # only presets for this bundle's printers (other bundles add their own)
        converted = tisma_merge_key(tisma_converter, 'print', src, presets)
        groups = upstream.merged_groups(presets, converted)
        merged_lists[presets] = {n: union for names, union in groups for n in names}
        in_bundle = set()
        for (kind, name) in list(b.sections):
            hit = upstream.orca_compatible(presets, name) if kind == 'print' and not name.startswith('*') else None
            if hit:
                in_bundle.add(hit[0])
        for names, union in groups:
            if any(n in in_bundle for n in names) or not any(sources.names.get((src[1], x)) in own for x in union):
                continue
            name = names[0]
            if name in taken:
                stats['print in the source program, its name already in the pack'] += 1
                continue
            values = presets.resolve(name)[0]
            own = values.get('compatible_printers') or []
            section = dict(converted(values, own if isinstance(own, list) else union))
            section['compatible_printers'] = ';'.join('"%s"' % x for x in union)
            section['compatible_printers_condition'] = ''
            b.sections[('print', name)] = section
            taken.add(name)
            out[(b.id, 'print', name)] = {'program': src[0], 'repository': src[1], 'commit': src[2],
                                          'file': presets.presets[name][0], 'merged': names}
    return out


def template_values(values, wanted, exclude=()):
    """The values of a source program's preset for the variables its machines' G-code uses (wanted), by name; not
    the ones in exclude."""
    return {k: v for k, v in sorted(values.items()) if k in wanted and k not in exclude}


def generated_time():
    """The time of the conversion (UTC), or SOURCE_DATE_EPOCH's when it is set (reproducible builds: the same pack
    from the same sources)."""
    epoch = os.environ.get('SOURCE_DATE_EPOCH')
    when = datetime.datetime.fromtimestamp(int(epoch), datetime.timezone.utc) if epoch and epoch.isdigit() else \
        datetime.datetime.now(datetime.timezone.utc)
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def asset_file(folder, name):
    """The file of a bundle folder that a model names, also when the name differs in case only (Geeetech names
    125X130.svg, the file is 125x130.svg; PrusaSlicer finds it on a case-insensitive disk)."""
    if not name or os.path.isfile(os.path.join(folder, name)):
        return name
    try:
        same = [f for f in os.listdir(folder) if f.lower() == name.lower()]
    except OSError:
        return name
    return same[0] if len(same) == 1 else name


PLATE_SHARE = 0.5  # a Cura platform enters when its plate (Z 0 +-3 mm) is under this share of the bed


def cura_bed(model, assets, mid, printers, printer_entries, sources, b, out, vdir, stats):
    """UltiMaker Cura's bed mesh of a model (its definition's platform and platform_offset), in the pack's bed frame
    (cura_platform), as assets.bed_model: when it has its plate where the bed is. The filled fields."""
    src = sources.of(b, stats)
    defs = src[3] if src and src[0] == 'cura' else None
    entry = next((printer_entries[r] for c, r, sla in printers
                  if c.get('pack_model', c.get('printer_model')) == mid and r in printer_entries), None)
    g = (entry or {}).get('gcode') or {}
    preset = (g.get('source') or {}).get('preset')
    if not defs or g.get('dialect') != 'cura' or preset not in defs.defs:
        return []
    meta = defs.resolve(preset)[2]
    mesh = meta.get('platform')
    bed = (entry['profile']['settings'].get('machine') or {}).get('bed')
    if not mesh or not bed:
        return []
    offset = meta.get('platform_offset')
    if isinstance(offset, str):
        offset = [float(x) for x in offset.split(',')]
    path = os.path.join(defs.resources, 'meshes', mesh)
    try:
        data, share = cura_platform.bed_model(path, offset, bed)
    except (OSError, ValueError, KeyError, IndexError) as e:
        stats['Cura bed mesh not read'] += 1
        return []
    if share < PLATE_SHARE:
        stats['Cura bed mesh left out: no plate at Z 0 under the bed'] += 1
        return []
    rel = os.path.join(vdir, 'assets', os.path.splitext(os.path.basename(mesh))[0] + '_bed.stl')
    full = os.path.join(out, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if not os.path.exists(full):
        with open(full, 'wb') as f:
            f.write(data)
    elif open(full, 'rb').read() != data:  # the same mesh with another offset or bed
        rel = os.path.join(vdir, 'assets', os.path.splitext(os.path.basename(mesh))[0] + '_' + slug(mid) + '_bed.stl')
        with open(os.path.join(out, rel), 'wb') as f:
            f.write(data)
    assets['bed_model'] = rel
    stats['Cura bed meshes'] += 1
    return ['assets.bed_model']


def model_from_source(model, assets, base, mid, out, vdir):
    """Fills what the bundle lost of a model and its source program has (the machine_model file of its
    OrcaSlicer-style vendor folder `base`): family, default materials and pictures, copied into the pack. Tisma
    Slicer's Creality Print and Elegoo Slicer bundles keep none of them. The filled fields."""
    sm = upstream.orca_machine_model(base, mid)
    if not sm:
        return []
    filled = []
    if not model['family'] and sm.get('family'):
        model['family'] = sm['family']
        filled.append('family')
    if not model['default_materials'] and sm.get('default_materials'):
        model['default_materials'] = [x.strip() for x in sm['default_materials'].split(';') if x.strip()]
        filled.append('default_materials')
    if sm.get('default_bed_type'):
        # The plate the program puts on the printer when the user has chosen none (a name, "Textured PEI Plate"):
        # it is what the G-code's curr_bed_type holds then. The Bambu Lab start G-code depends on it ("G29.1 Z{-0.02}
        # ; for Textured PEI Plate"), and the format conversion keeps nothing of the machine_model file.
        model['default_bed_type'] = sm['default_bed_type']
        filled.append('default_bed_type')
    for key, f in (('thumbnail', mid + '_cover.png'), ('bed_model', sm.get('bed_model', '')),
                   ('bed_texture', sm.get('bed_texture', ''))):
        # The file's name as it is on disk: a preset may write it with other capitals, which the program finds on a
        # case-insensitive disk (the bed models of the Guider 3 Ultra, the Adventurer 3 and the Z-Bolt S1000).
        f = asset_file(base, f) if f else ''
        src = os.path.join(base, f) if f else ''
        if key not in assets and f and os.path.isfile(src):
            rel = os.path.join(vdir, 'assets', f)
            os.makedirs(os.path.dirname(os.path.join(out, rel)), exist_ok=True)
            shutil.copyfile(src, os.path.join(out, rel))
            assets[key] = rel
            filled.append('assets.' + key)
    return filled


def lost_values(kind, c, source, dialect=None, conv=None, nozzle=0.4):
    """{PrusaSlicer key: bundle text} of the options of the translation table of a kind that the bundle lacks and the
    source program's preset (its values, with the source names) gives. With Tisma Slicer's converter (conv), as it
    converts the whole preset (names, units, percent bases, brim_type, accelerations in %…); without it, by name: a
    value that the source program names otherwise gets PrusaSlicer's name (VALUE_NAMES), one PrusaSlicer does not
    have is left out."""
    if conv is not None:
        keys = {k for e in translation.TABLE[kind]
                for k in (e['from'] if isinstance(e.get('from'), list) else [e.get('from')]) if k}
        out = {k: v for k, v in sorted(conv.convert(kind, dict(source), nozzle).items()) if k in keys and k not in c}
        # Options that converter does not know (before Tisma Slicer e54d3a2 it missed the per-axis machine limits,
        # which PrusaSlicer defines in a loop over the axes) or whose OrcaSlicer name it does not rename
        # (machine_max_speed_* is machine_max_feedrate_*): by name, as below.
        unknown = {k: v for k, v in lost_values(kind, c, source, dialect).items()
                   if k not in conv.types or k in MACHINE_RENAMES or k in NOT_CONVERTED}
        return dict(unknown, **out)
    names_of = VALUE_NAMES.get(dialect, {})
    back = {v: k for k, v in upstream.ORCA_TO_PRUSA.items()}
    out = {}
    for e in translation.TABLE[kind]:
        for key in (e['from'] if isinstance(e.get('from'), list) else [e.get('from')]):
            if not key or key in c or key in out:
                continue
            name = MACHINE_RENAMES.get(key, back.get(key, key))
            if name not in source:
                continue
            v = source[name]
            if key in names_of and isinstance(v, str):
                if names_of[key].get(v, v) is None:
                    continue
                v = names_of[key].get(v, v)
            out[key] = ','.join(str(x) for x in v) if isinstance(v, list) else \
                ('1' if v is True else '0' if v is False else str(v))
    return out


def same_value(a, b):
    """Two bundle texts with the same value (quotes, number formatting)."""
    a, b = str(a).strip().strip('"'), str(b).strip().strip('"')
    if a == b:
        return True
    try:
        return [float(x) for x in a.split(',')] == [float(x) for x in b.split(',')]
    except ValueError:
        return False


def usable_models(b):
    """The printer models of a bundle whose every printer has a nozzle in mm and a print preset of its own (an
    instantiated one that lists it)."""
    printers = collections.defaultdict(list)
    for (kind, name) in b.sections:
        if kind == 'printer' and not name.startswith('*'):
            try:
                c = b.flat(kind, name, b.sections)
            except KeyError:
                continue
            printers[c.get('printer_model', '')].append((name, c))
    listed = set()
    for (kind, name), values in b.sections.items():
        if kind == 'print' and not name.startswith('*'):
            listed.update(x.strip().strip('"') for x in values.get('compatible_printers', '').split(';') if x.strip())
    return {mid for mid in b.models if printers.get(mid) and all(
        num((c.get('nozzle_diameter') or '').split(',')[0]) and name in listed for name, c in printers[mid])}


def drop_models(b, models):
    """Takes printer models out of a bundle, with their printers and the prints and filaments only for them."""
    gone = set()
    for (kind, name), values in list(b.sections.items()):
        if kind == 'printer' and not name.startswith('*') and values.get('printer_model') in models:
            gone.add(name)
            del b.sections[(kind, name)]
    for mid in models:
        b.models.pop(mid, None)
    for (kind, name), values in list(b.sections.items()):
        cps = [x.strip().strip('"') for x in values.get('compatible_printers', '').split(';') if x.strip()]
        if kind in ('print', 'filament') and cps and all(c in gone for c in cps):
            del b.sections[(kind, name)]
    return gone


def replace_models(old, new, stats=None):
    """Takes out of the bundle old the printer models that the bundle new has (the same model by name, without the
    vendor's words), their printers, and the print and filament presets that new has by name or that are only for
    those printers. A model of new that cannot be used (a printer without a nozzle in mm or without a print preset;
    usable_models) stays from old and is taken out of new. The names of the printers taken out of old."""
    words = vendor_words(old.vendor.get('name', ''), old.id) | vendor_words(new.vendor.get('name', ''), new.id) | \
        vendor_words(new.vendor.get('name', ''), old.id)
    ours = {canonical_model(m.get('name', mid) or mid, words) for mid, m in old.models.items()}
    unusable = {mid for mid in set(new.models) - usable_models(new)
                if canonical_model(new.models[mid].get('name', mid) or mid, words) in ours}
    if unusable:
        if stats is not None:
            stats['official models left as the replaced bundle has them (not usable: %s)' % new.id] += len(unusable)
        drop_models(new, unusable)
    theirs = {canonical_model(m.get('name', mid) or mid, words) for mid, m in new.models.items()}
    gone_models = {mid for mid, m in old.models.items() if canonical_model(m.get('name', mid) or mid, words) in theirs}

    def variants(b, models):  # {canonical model: {printer variant}}
        out = collections.defaultdict(set)
        for (kind, name), values in b.sections.items():
            if kind == 'printer' and not name.startswith('*') and values.get('printer_model') in models:
                try:
                    v = b.flat(kind, name, b.sections).get('printer_variant', '')
                except KeyError:
                    v = values.get('printer_variant', '')
                mid = values['printer_model']
                out[canonical_model(b.models.get(mid, {}).get('name', mid) or mid, words)].add(v.strip())
        return out
    official_variants = variants(new, set(new.models))
    gone, kept = set(), collections.defaultdict(list)
    for (kind, name), values in list(old.sections.items()):
        if kind == 'printer' and not name.startswith('*') and values.get('printer_model') in gone_models:
            mid = values['printer_model']
            model = canonical_model(old.models[mid].get('name', mid) or mid, words)
            try:
                variant = old.flat(kind, name, old.sections).get('printer_variant', '').strip()
            except KeyError:
                variant = values.get('printer_variant', '').strip()
            if variant and variant not in official_variants.get(model, ()):
                # A variant the manufacturer's model lacks stays from old: the pack adds it to that model (a second
                # source's nozzle, build_models).
                kept[mid].append(variant)
                if stats is not None:
                    stats['replaced variants the official model lacks, kept'] += 1
                continue
            gone.add(name)
            del old.sections[(kind, name)]
    for mid in gone_models:
        if kept.get(mid):
            old.models[mid] = dict(old.models[mid], variants='; '.join(kept[mid]))
        else:
            del old.models[mid]
    drop = set()
    for (kind, name), values in old.sections.items():
        if kind not in ('print', 'filament') or name.startswith('*'):
            continue
        cps = [x.strip().strip('"') for x in values.get('compatible_printers', '').split(';') if x.strip()]
        if (kind, name) in new.sections or (cps and all(c in gone for c in cps)):
            drop.add((kind, name))
    # A preset that a remaining one inherits from stays (unless new has one of that name, which the other takes).
    changed = True
    while changed:
        changed = False
        for (kind, name), values in old.sections.items():
            if (kind, name) in drop:
                continue
            for parent in [x.strip().strip('"') for x in values.get('inherits', '').split(';') if x.strip()]:
                if (kind, parent) in drop and (kind, parent) not in new.sections:
                    drop.discard((kind, parent))
                    changed = True
    for key in drop:
        del old.sections[key]
    return gone


def official_differences(official, profiles, stats, loaded=None):
    """What the bundles made from the manufacturers' own slicers change against the bundle they replace: for every
    preset in both (the same name, as Tisma Slicer's converter writes them), the keys with another value.
    [{official, replaced, kind, name, key, replaced_value, official_value}]; counts give the presets only in one."""
    out = []
    groups = collections.defaultdict(list)
    for path, gone in sorted(official.items()):
        groups[gone].append((loaded or {}).get(path) or Bundle(path))  # as used: without the unusable models
    for gone, news in sorted(groups.items()):
        old = Bundle(os.path.join(profiles, gone + '.ini'))
        for new in news:
            for kind, name in new.sections:
                if name.startswith('*'):
                    continue
                if (kind, name) not in old.sections:
                    stats['official presets not in the replaced bundle (%s)' % kind] += 1
                    continue
                try:
                    a, b = old.flat(kind, name, old.sections), new.flat(kind, name, new.sections)
                except KeyError:  # a parent in another bundle (the filament library)
                    stats['official presets not compared (a parent in another bundle)'] += 1
                    continue
                for k in sorted(set(a) | set(b)):
                    if k in ('inherits', 'compatible_printers_condition') or same_value(a.get(k, ''), b.get(k, '')):
                        continue
                    out.append({'official': new.id, 'replaced': gone, 'kind': kind, 'name': name, 'key': k,
                                'replaced_value': a.get(k), 'official_value': b.get(k)})
        stats['replaced presets not in the official bundles'] += sum(
            1 for key in old.sections if not key[1].startswith('*') and not any(key in n.sections for n in news))
    stats['official values over the replaced bundle\'s'] = len(out)
    return out


def source_over_bundle(kind, c, source, conv, nozzle=None, kept=None):
    """{PrusaSlicer key: (bundle text, source text)} of the options of the translation table of a kind that the bundle
    has with another value than the source program's preset gives through Tisma Slicer's converter (conv): the
    profile behaves as in its source program (owner's rule). For a print of any nozzle (nozzle None), the line widths
    are left as the bundle has them: the source's are a percent of each printer's nozzle. A print for belt printers
    (Tisma Slicer's belt bundles name BELT_ in its condition) keeps the bundle's brim: the engine refuses a brim on a
    belt printer, where VertexSlice prints the 5 mm of its generic process; kept (a dict) gets those of the keys left as
    the bundle has them that differ from the source's, {key: (bundle text, source text)}."""
    keys = {k for e in translation.TABLE[kind]
            for k in (e['from'] if isinstance(e.get('from'), list) else [e.get('from')]) if k}
    got = conv.convert(kind, dict(source), nozzle or 0.4)
    belt = kind == 'print' and 'BELT_' in c.get('compatible_printers_condition', '')
    out = {}
    for k in sorted(keys & set(got) & set(c)):
        if nozzle is None and kind == 'print' and k.endswith('extrusion_width'):
            continue
        if belt and k == 'brim_width':
            if kept is not None and not same_value(c[k], got[k]):
                kept[k] = (c[k], got[k])
            continue
        if not same_value(c[k], got[k]):
            out[k] = (c[k], got[k])
    return out


def leaves(d, prefix=''):
    """(group.key, value) of a profile's settings; the G-code variables one level deeper (machine.variables.x)."""
    for k, v in d.items():
        if isinstance(v, dict) and (not prefix or prefix == 'machine.' and k == 'variables'):
            yield from leaves(v, prefix + k + '.')
        else:
            yield prefix + k, v


def fill_lost(settings, full):
    """Puts in settings the values of full (the translation with the lost values) that settings lacks; their paths."""
    have = dict(leaves(settings))
    filled = []
    for path, value in leaves(full):
        if path not in have and not path.startswith('_'):
            node = settings
            parts = path.split('.')
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = clean_num(value) if isinstance(value, float) else value
            filled.append(path)
    return filled


def map_printer(c, texts=None):
    """texts: the start and end G-code to convert, when not the bundle's own (engine_texts)."""
    if texts is None:
        texts = {k: gcode_text(c[k]) for k in ('start_gcode', 'end_gcode') if c.get(k)}

    def gcode_template(e, c, s):
        used = []
        for key in ('start_gcode', 'end_gcode'):
            if texts.get(key):
                text, why = engine_gcode(texts[key], c)
                if text is not None:
                    put(s, 'machine', key, text)
                    used.append(key)
                else:
                    s.setdefault('_notes', {})[key] = why
        return bool(used), used
    return translation.translate('printer', c, rules={'gcode_template': gcode_template})


def map_filament(c):
    return translation.translate('filament', c)


def map_print(c, nozzle):
    return translation.translate('print', c, nozzle=nozzle)


def map_resin_printer(c):
    return translation.translate('printer_sla', c)


def map_resin_material(c):
    return translation.translate('sla_material', c)


def map_resin_print(c):
    return translation.translate('sla_print', c)


NOZZLE_CONDITION = re.compile(r'(?:^|\band\b|&&|\()\s*nozzle_diameter\[0\]\s*==\s*"?(\d+(?:\.\d+)?)"?\s*(?=\)|\band\b|&&|$)')
NOZZLE_NAME = re.compile(r'(?i)(?<![\d.])(\d+(?:\.\d+)?)\s*(?:mm)?\s*nozzle\b|\bnozzle\s*(\d+(?:\.\d+)?)(?![\d.])')


def print_nozzle(name, c, compatible, pool):
    """(nozzle, how) of a print profile: the nozzle of all its printers; or the one its condition requires (a
    "nozzle_diameter[0]==X" that every printer must meet); or the one its name says ("0.2 nozzle", "0.6mm nozzle"),
    when its printers do not say otherwise. (None, None) when nothing says it."""
    nozzles = set()
    if compatible:
        nozzles = {num(dict(pc).get('nozzle_diameter')) for pc, rel in pool if rel in compatible} - {None}
        if len(nozzles) == 1:
            return nozzles.pop(), 'printers'
    cond = c.get('compatible_printers_condition', '').strip().strip('"')
    if ' or ' not in cond and '||' not in cond:
        found = {float(x) for x in NOZZLE_CONDITION.findall(cond)}
        if len(found) == 1:
            return found.pop(), 'condition'
    found = {float(a or b) for a, b in NOZZLE_NAME.findall(name)}
    if len(found) == 1:
        n = found.pop()
        if 0.1 <= n <= 3 and (not nozzles or n in nozzles):
            return n, 'name'
    return None, None


# ---------------------------------------------------------------------------------------------------------------------
# Pack writer

def slug(text):
    s = re.sub(r'[^A-Za-z0-9._@+-]+', '_', text).strip('_')
    return s[:120] or 'profile'


class Writer:
    def __init__(self, out):
        self.out = out
        self.taken = set()
        self.stats = collections.Counter()
        self.unmapped = collections.defaultdict(collections.Counter)
        self.left_out = []
        self.over = []  # values of the source program over the bundle's: {profile, key, bundle, source}

    def path(self, *parts):
        base = os.path.join(*parts)
        stem, ext = os.path.splitext(base)
        n = 1
        while base.lower() in self.taken:
            n += 1
            base = '%s (%d)%s' % (stem, n, ext)
        self.taken.add(base.lower())
        return base

    def write(self, rel, data):
        full = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=False)
            f.write('\n')


# PRESET_IDENTITY_KEYS
#   What tells one preset of the OrcaSlicer family from another without being a value of the filament: its name and
#   identifiers, where it inherits from, and the printers it is for. Two presets that are equal in everything else
#   are the same filament for different printers; anything else that differs (a pressure advance, a flow ratio, a
#   temperature) makes them two filaments.
PRESET_IDENTITY_KEYS = frozenset((
    'name', 'inherits', 'from', 'type', 'version', 'instantiation', 'setting_id', 'filament_id', 'base_id',
    'filament_settings_id', 'renamed_from', 'description', 'compatible_printers', 'compatible_printers_condition',
    'compatible_prints', 'compatible_prints_condition', 'include', 'is_custom_defined'))

# PROGRAM_WRITTEN_FILAMENT_KEYS
#   Filament values that the programs of the OrcaSlicer family write into the G-code themselves, with no variable
#   in any template, so the engine needs them to write the same lines:
#     - the pressure advance (SET_PRESSURE_ADVANCE or M900 at the start and at each filament change, when it is
#       enabled) and its adaptive form;
#     - the air filtration and exhaust fan (speed while printing and when the print ends);
#     - the auxiliary part fan (M106 P2: its speed in percent, the first layers it stays off and the layer it reaches
#       full speed) and the second one of the Bambu Lab H3C (M106 P10, the "optional_..." keys). Without the speed
#       the fan never turns on: Creality Print's K2, K1 and Ender-3 V3 printers print with it at 80 %;
#     - the chamber: whether the printer is told to heat it, to what temperature and from which layer (Creality
#       Print's activate_chamber_layer), and QIDI Studio's box_temperature for its filament box.
#   They go into a filament's source_values with the template variables, whichever printers the dialect has. A key
#   that the source preset does not set is not written. Before, only the ones some machine template of the dialect
#   used as a variable were kept: Creality Print's filaments had no pressure advance at all.
PROGRAM_WRITTEN_FILAMENT_KEYS = frozenset((
    'enable_pressure_advance', 'pressure_advance', 'adaptive_pressure_advance', 'adaptive_pressure_advance_model',
    'adaptive_pressure_advance_overhangs', 'adaptive_pressure_advance_bridges',
    'activate_air_filtration', 'during_print_exhaust_fan_speed', 'complete_print_exhaust_fan_speed',
    'additional_cooling_fan_speed', 'close_additional_fan_first_x_layers', 'additional_fan_full_speed_layer',
    'optional_cooling_fan_speed', 'close_optional_fan_first_x_layers', 'optional_fan_full_speed_layer',
    'activate_air_filtration_during_print', 'activate_air_filtration_on_completion',
    'activate_chamber_temp_control', 'chamber_temperature', 'chamber_temperatures', 'chamber_minimal_temperature',
    'activate_chamber_layer', 'box_temperature',
    # Bambu Studio's long retraction when a filament is cut (H2D and the others with a cutter): the program writes
    # the retraction itself before the cut.
    'long_retractions_when_ec', 'retraction_distances_when_ec',
    # The filament's identifier in the program ("GFA00", Bambu PLA Basic). The program makes the list "filament_ids"
    # of a print from it, which the Bambu Lab H3C and A2L G-code writes ("M1002 set_next_filament_id:GFA00").
    'filament_id'))

# PRINT_KEYS_BY_SOURCE_NAME
#   Print values that a machine G-code of the OrcaSlicer family reads by name and that PrusaSlicer has under the
#   same name, so the rule "only what PrusaSlicer does not have" would leave them out although the engine has no
#   setting for them: the profile's notes (RH3D's E3NG start G-code branches on notes being "normal").
PRINT_KEYS_BY_SOURCE_NAME = ('notes',)

# PRINT_KEYS_KEPT_AS_THE_SOURCE_HAS_THEM
#   Print values of the OrcaSlicer family whose meaning the format conversion cannot keep, so the factory value
#   goes into the print's source_values as it is, whenever the source preset sets it:
#     brim_type  "auto_brim" (a brim only where the program decides the part needs one) has no PrusaSlicer
#                equivalent and is converted to "outer_only", a brim always: 522 factory profiles got a brim they
#                do not always have, and 5 "no_brim" ones too. With the factory word the engine can do the same
#                as the program. A preset without brim_type gets no value.
#     *_jerk     the jerk in mm/s the program sets for each kind of line (M205, or Klipper's square corner velocity);
#                default_jerk 0 means the program sets none of them. PrusaSlicer has no such settings.
#     timelapse_type  "0" one picture each layer, "1" the smooth one, "-1" never writes the timelapse G-code
#                (Creality Hi, SPARKX i7). PrusaSlicer has no such setting. A preset without it takes the program's
#                own default, which is not the same everywhere: "-1" in Creality Print, "0" in the others.
PRINT_KEYS_KEPT_AS_THE_SOURCE_HAS_THEM = (
    'brim_type', 'default_jerk', 'outer_wall_jerk', 'inner_wall_jerk', 'infill_jerk', 'top_surface_jerk',
    'travel_jerk', 'initial_layer_jerk', 'timelapse_type')


def print_source_values(source_values, variables):
    """The source program's values that go with a print profile (its "source_values").

    source_values  the preset of the source program, inheritance resolved: {its option name: value}.
    variables      the names that the machine G-code of the preset's dialect reads.
    Returns {option: value}, sorted by name; only options the preset sets.

    Variables that PrusaSlicer has too are left out (the engine fills them from the translated print settings, and
    OrcaSlicer's per-extruder list would take the place of its number), except PRINT_KEYS_BY_SOURCE_NAME, which the
    engine has no setting for. PRINT_KEYS_KEPT_AS_THE_SOURCE_HAS_THEM go whether a template reads them or not."""
    given = template_values(source_values, variables, exclude=OPTION_TYPES)
    for key in PRINT_KEYS_BY_SOURCE_NAME:
        if key in variables and source_values.get(key) not in (None, ''):
            given[key] = source_values[key]
    for key in PRINT_KEYS_KEPT_AS_THE_SOURCE_HAS_THEM:
        if source_values.get(key) not in (None, ''):
            given[key] = source_values[key]
    return dict(sorted(given.items()))


# ---------------------------------------------------------------------------------------------------------------------
# Object labels: the program's default

def excludes_objects_by_default(sources, repo):
    """Whether the program of a repository labels objects so they can be cancelled when a preset says nothing: the
    default of "exclude_object" in its own PrintConfig.cpp (yes in QIDI Studio and Bambu Studio, no in OrcaSlicer).

    sources  the Sources with the checkouts given by --upstream.
    repo     the repository of the program.
    Returns False when the checkout or the file is not there. Read once per repository."""
    if repo not in sources.excluding:
        have = sources.repos.get(repo)
        config = os.path.join(have[0], 'src', 'libslic3r', 'PrintConfig.cpp') if have else None
        sources.excluding[repo] = bool(config and os.path.exists(config) and
                                       flag(upstream.program_defaults(config).get('exclude_object', '0')))
    return sources.excluding[repo]


def default_object_labels(preset, printers, excludes):
    """The "gcode.object_labels" of a print profile whose preset leaves it to the program's default.

    preset    the source program's preset, inheritance resolved, or None when there is none.
    printers  the configurations (bundle keys) of the printers the profile is for.
    excludes  whether that program's default is to label objects (excludes_objects_by_default).
    Returns 'firmware' or None.

    Tisma Slicer's converter applies OrcaSlicer's default (no labels) to every program, so QIDI's prints lost the
    EXCLUDE_OBJECT_START/END their own slicer writes and no object could be cancelled. The programs write those
    commands for Klipper only, so every printer of the profile has to be a Klipper one."""
    if not excludes or preset is None or 'exclude_object' in preset or 'gcode_label_objects' in preset:
        return None
    if not printers or any(dict(c).get('gcode_flavor') != 'klipper' for c in printers):
        return None
    return 'firmware'


# ---------------------------------------------------------------------------------------------------------------------
# Filament diameter and Cura's materials

# FILAMENT_DIAMETER_DEFAULT_MM
#   Diameter, in mm, that PrusaSlicer and the OrcaSlicer family use for a filament preset that states none
#   (PrintConfig.cpp, filament_diameter: 1.75). 30 filaments of the pack state none (27 of Anycubic's MEGA). It is
#   written into the profile with "machine.filament_diameter" in from_program_default, so that nobody has to guess:
#   a wrong diameter changes the extruded volume by its square (2.85 taken as 1.75 extrudes 2.65 times too much).
FILAMENT_DIAMETER_DEFAULT_MM = 1.75

# CURA_MATERIAL_KEYS
#   Setting of a Cura material file (.xml.fdm_material) -> the PrusaSlicer filament options with the same meaning.
#   Temperatures in degrees C, retraction in mm and mm/s, fan in percent. A setting that is not here has no
#   filament option ("standby temperature", "adhesion tendency"...) and is left out.
CURA_MATERIAL_KEYS = {
    'print temperature': ('temperature', 'first_layer_temperature'),
    'heated bed temperature': ('bed_temperature', 'first_layer_bed_temperature'),
    'retraction amount': ('filament_retract_length',),
    'retraction speed': ('filament_retract_speed',),
    'print cooling': ('min_fan_speed', 'max_fan_speed'),
}

# CURA_MATERIAL_FALLBACK
#   Filament option -> the machine setting whose value Cura uses when the material states no temperature
#   (fdmprinter.def.json: material_print_temperature takes default_material_print_temperature).
CURA_MATERIAL_FALLBACK = {'temperature': 'default_material_print_temperature',
                          'bed_temperature': 'default_material_bed_temperature'}

# CURA_DENSITY_MAX
#   Largest density, in g/cm3, taken from a material file (the densest metal is below 23). Eazao's clay says 1600,
#   which is in another unit: it is left out instead of guessing which. Lower and a metal-filled filament would lose
#   its density; higher and the weight of a print would come out a thousand times too large.
CURA_DENSITY_MAX = 25

# CURA_GENERIC_MATERIALS
#   Cura's generic materials that a definition may prefer -> the same generic of OrcaSlicer's library, which the
#   conversion tool gives every Cura printer. generic_pla is what the tool already uses as the default.
CURA_GENERIC_MATERIALS = {'generic_abs': 'Generic ABS @Orca @Template'}

# Filaments that add_cura_materials made: (bundle, name) -> {"repository", "commit", "file"} of the material.
CURA_MATERIAL_SOURCE = {}


def read_cura_material(path, definition):
    """A Cura material file as (name, {PrusaSlicer filament option: text}).

    path        the .xml.fdm_material file.
    definition  the machine's definition id: the settings that the file gives for that machine ("machine" with its
                machine_identifier) replace the general ones, as in Cura.

    The name is the brand and the label ("Structur3d DAP 100% Silicone")."""
    ns = {'m': 'http://www.ultimaker.com/material'}
    root = xml.etree.ElementTree.parse(path).getroot()

    def text(where):
        return (root.findtext(where, '', ns) or '').strip()

    brand, label = text('m:metadata/m:name/m:brand'), text('m:metadata/m:name/m:label')
    kind = text('m:metadata/m:name/m:material')
    stated = {e.get('key'): (e.text or '').strip() for e in root.findall('m:settings/m:setting', ns)}
    for machine in root.findall('m:settings/m:machine', ns):
        if definition in [i.get('product') for i in machine.findall('m:machine_identifier', ns)]:
            stated.update({e.get('key'): (e.text or '').strip() for e in machine.findall('m:setting', ns)})
    values = {'filament_type': kind.upper() if kind.upper() in ('PLA', 'ABS', 'PETG') else kind,
              'filament_vendor': brand}
    diameter, density = num(text('m:properties/m:diameter')), num(text('m:properties/m:density'))
    if diameter:
        values['filament_diameter'] = '%g' % diameter
    if density and density <= CURA_DENSITY_MAX:
        values['filament_density'] = '%g' % density
    if text('m:metadata/m:color_code'):
        values['filament_colour'] = text('m:metadata/m:color_code')
    for key, options in CURA_MATERIAL_KEYS.items():
        if num(stated.get(key)) is not None:
            values.update({option: '%g' % num(stated[key]) for option in options})
    name = label or kind
    return (name if name.lower().startswith(brand.lower()) else '%s %s' % (brand, name)), values


def add_cura_materials(bundles, cura, folder, repository, commit, stats):
    """Gives the Cura printers the material that their machine definition prefers, as their default filament.

    bundles     the loaded bundles; those of Cura get a filament section per material and the new default in their
                printer sections (changed in place).
    cura        the upstream.CuraDefinitions reader.
    folder      a checkout of UltiMaker's fdm_materials.
    repository, commit  of that checkout, for the filament's provenance.
    stats       counter of the conversion.

    The conversion tool gives every Cura printer the same generic PLA, at 220 C. That is wrong for a machine that
    does not print plastic: Eazao's clay printers and Structur3d's Discov3ry (silicone, 3.175 mm) name a material at
    0 C. The filament is only for the printers whose definition prefers it. A machine without a heated bed gets a
    bed at 0; a temperature that the material does not state is the one Cura takes from the definition."""
    for b in bundles:
        if not b.id.startswith('Cura_'):
            continue
        made = {}  # (name, values) -> (filament name, its values)
        for (kind, printer), section in list(b.sections.items()):
            if kind != 'printer' or printer.startswith('*'):
                continue
            m = re.search(r'CURA_DEFINITION_(\S+?)(?:\\n|$)', section.get('printer_notes', ''))
            if not m or m.group(1) not in cura.defs:
                continue
            definition = m.group(1)
            material = cura.properties(definition)[2].get('preferred_material', '')
            if material in CURA_GENERIC_MATERIALS:
                section['default_filament_profile'] = CURA_GENERIC_MATERIALS[material]
                stats['Cura printers with their preferred generic material'] += 1
                continue
            path = os.path.join(folder, material + '.xml.fdm_material')
            if not material or material.startswith('generic_') or not os.path.isfile(path):
                continue
            name, values = read_cura_material(path, definition)
            for option, setting in CURA_MATERIAL_FALLBACK.items():
                given = cura.effective(definition, setting)
                if option not in values and isinstance(given, (int, float)):
                    values[option] = values['first_layer_' + option] = '%g' % given
            if cura.effective(definition, 'machine_heated_bed') is not True:
                values['bed_temperature'] = values['first_layer_bed_temperature'] = '0'
            key = (name, tuple(sorted(values.items())))
            if key not in made:
                full = '%s @%s' % (name, b.id)
                if ('filament', full) in b.sections:  # the same material with other values for another machine
                    full = '%s @%s' % (name, section.get('printer_model', printer))
                values['compatible_printers'] = ''
                b.sections[('filament', full)] = values
                made[key] = (full, values)
                CURA_MATERIAL_SOURCE[(b.id, full)] = {'repository': repository, 'commit': commit,
                                                      'file': os.path.basename(path)}
                stats['filaments from Cura\'s materials'] += 1
            full, values = made[key]
            values['compatible_printers'] = ';'.join(
                [x for x in values['compatible_printers'].split(';') if x] + ['"%s"' % printer])
            section['default_filament_profile'] = '"%s"' % full
            stats['Cura printers with their preferred material'] += 1


def bundle_family(bundle_id):
    """The family of programs that a bundle's profiles come from: 'cura', 'prusaslicer' or 'orcaslicer' (with its
    forks: Bambu Studio, Creality Print...). It says which shared filaments its program offers its printers."""
    if bundle_id.startswith('Cura_') or bundle_id == 'Belt_BLACKBELT_3D':
        return 'cura'
    return 'orcaslicer' if bundle_id in BUNDLE_PROGRAM else 'prusaslicer'


# HOTTER_THAN_FACTORY_C
#   How many degrees above the factory filament's nozzle temperature a replacement may be before another of the same
#   type, closer to it, is looked for. Too low and printers change filament for a few degrees; too high and a hot end
#   runs hotter than its maker intended.
HOTTER_THAN_FACTORY_C = 10


# MATERIAL_TYPES
#   The filament types looked for in a name, the longer ones first ("PLA-CF" is not "PLA", "PETG" is not "PET").
MATERIAL_TYPES = ('PLA-CF', 'PETG-CF', 'PET-CF', 'PA-CF', 'PCTG', 'PETG', 'PET', 'PLA', 'ABS', 'ASA', 'TPU', 'PC', 'PA')


def material_name(text):
    """The filament type that a text says ("Flashforge Generic PLA @G3U" or "PLA Basic": PLA), or None."""
    upper = (text or '').upper().replace('PACF', 'PA-CF')
    for kind in MATERIAL_TYPES:
        if re.search(r'(?<![A-Z])%s(?![A-Z])' % kind, upper):
            return kind
    return None


def library_name(name):
    """A shared filament's name as the pack has it: the programs' "@System" is "@Orca" after the conversion."""
    return re.sub(r'@[Ss]ystem\b', '@Orca', name)


def printer_filament_diameter(b, c, cura, everything):
    """The filament diameter, in mm, that a printer is made for, or None when nothing says it.

    b, c        the printer's bundle and its values.
    cura        the CuraDefinitions reader, or None.
    everything  the sections of all the bundles.

    For a Cura printer, the material_diameter of its first extruder's definition (or its own); for the others, the
    diameter of the filament that the printer names as its default."""
    m = re.search(r'CURA_DEFINITION_(\S+?)(?:\\n|$)', c.get('printer_notes', ''))
    if m and cura and m.group(1) in cura.defs:
        definition = m.group(1)
        stated, _, meta = cura.properties(definition)
        trains = meta.get('machine_extruder_trains') or {}
        first = trains[min(trains, key=int)] if trains else None
        where = definition if 'material_diameter' in stated or first not in cura.defs else first
        value = cura.effective(where, 'material_diameter')
        return float(value) if isinstance(value, (int, float)) else None
    names = split_list(c.get('default_filament_profile', ''))
    try:
        f = b.flat('filament', names[0].strip('"'), everything) if names else {}
    except KeyError:
        return None
    return num((split_list(f.get('filament_diameter', '')) or [None])[0])


# RENAMED_PRINTERS_FILE
#   The table of printer identifiers ("<model file>#<variant>") that a published pack had and this one no longer
#   has: "renamed" {old identifier: the identifier of the same machine now}, "retired" {old identifier: why it is
#   gone}. An application keeps the identifier of each printer its user added, and updates by it: without this
#   table a printer whose bundle changed (the Bambu Lab ones moved from OrcaSlicer's bundle to Bambu Studio's) is
#   never updated. An entry is added by hand when a published identifier disappears; tools/check_pack.py fails
#   until it is.
RENAMED_PRINTERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'renamed_printers.json')


def renamed_printers(index, stats):
    """Writes the renamed and retired printers of RENAMED_PRINTERS_FILE into the index.

    index  the pack's index, with its "printers" list complete.
    stats  counter of the conversion.

    Only what applies to this pack is written: an old identifier that the pack has again is left out, and a
    renamed one whose new identifier is not in the pack is counted and left out (tools/check_pack.py then reports
    the old identifier as lost)."""
    if not os.path.isfile(RENAMED_PRINTERS_FILE):
        return
    table = json.load(open(RENAMED_PRINTERS_FILE, encoding='utf-8'))
    have = set(index['printers'])
    renamed = {}
    for old, new in sorted(table.get('renamed', {}).items()):
        if old in have:
            continue
        if new in have:
            renamed[old] = new
        else:
            stats['renamed printer whose new identifier is not in the pack'] += 1
    retired = {old: why for old, why in sorted(table.get('retired', {}).items()) if old not in have}
    if renamed:
        index['renamed_printers'] = renamed
        stats['renamed printers'] = len(renamed)
    if retired:
        index['retired_printers'] = retired
        stats['retired printers'] = len(retired)


# BUNDLE_ORIGINS
#   Where each bundle of the input folder came from, as tools/fetch_sources.py wrote it (bundles.json, given with
#   --bundle-origins): "prusaslicer" {bundle: {"repository", "commit", "file", "config_version"}} for the bundles
#   copied from Prusa's profile repositories, "tisma_slicer" [bundle] for the ones Tisma Slicer wrote itself, and
#   "program" (PrusaSlicer's version and commit). Empty when the converter is run on a folder without that file
#   (the tests, or a folder of bundles of unknown origin): then nothing is said about the origin of a plain bundle
#   beyond its format.
BUNDLE_ORIGINS = {}

# BUNDLE_PROGRAM
#   bundle id -> the program its profiles were converted from, as the conversion tool wrote it in the bundle's first
#   line ("# Profiles converted from Bambu Studio (https://...), AGPLv3.", or "# ... belt printer converted from
#   Creality Print (https://..."). Filled when the bundles are loaded; it
#   names the origin of the bundles made from the manufacturers' own slicers, whose names follow no fixed prefix.
BUNDLE_PROGRAM = {}


def converted_from(path):
    """The program named in the first line of a converted bundle, or None for a bundle that is not a conversion.

    path  the bundle (.ini)."""
    with open(path, encoding='utf-8', errors='replace') as f:
        m = re.search(r'converted from (.+?) \(https?://', f.readline())
    return m and m.group(1)


def license_of(bundle_id):
    """(SPDX licence, a few words on where its profiles come from) of a bundle, by its name.

    The licence of a converted bundle is its source program's (the header the conversion tool writes names it; the
    commits and licence files are in sources.json)."""
    if bundle_id in BUNDLE_ORIGINS.get('tisma_slicer', ()):
        return 'AGPL-3.0-or-later', 'Tisma Slicer vendor profiles (no other program has them)'
    if bundle_id.startswith('UVtools_'):
        return 'AGPL-3.0-or-later', 'UVtools resin printer profiles'
    if bundle_id.startswith('Cura_') or bundle_id == 'Belt_BLACKBELT_3D':
        return 'LGPL-3.0-or-later', 'UltiMaker Cura / BlackBelt Cura definitions'
    if bundle_id.startswith('Orca_'):
        return 'AGPL-3.0-or-later', 'OrcaSlicer profiles'
    if bundle_id.startswith('CrealityPrint_'):
        return 'AGPL-3.0-or-later', 'Creality Print profiles'
    if bundle_id.startswith('ElegooSlicer_'):
        return 'AGPL-3.0-or-later', 'Elegoo Slicer profiles'
    if bundle_id in BUNDLE_PROGRAM:
        return 'AGPL-3.0-or-later', '%s profiles' % BUNDLE_PROGRAM[bundle_id]
    if bundle_id in BUNDLE_ORIGINS.get('prusaslicer', ()):
        return 'AGPL-3.0-or-later', 'PrusaSlicer vendor profiles (Prusa\'s profile repositories)'
    return 'AGPL-3.0-or-later', 'PrusaSlicer / Tisma Slicer vendor profiles'


OFFICIAL_VENDORS = {}  # bundle made from a manufacturer's own slicer -> the canonical name of its vendor


def canonical_vendor(bundle_id):
    if bundle_id in OFFICIAL_VENDORS:  # QIDIStudio_Q_Series: Qidi
        return OFFICIAL_VENDORS[bundle_id]
    s = re.sub(r'^(orca|crealityprint|elegooslicer|cura|belt|uvtools)_', '', bundle_id.lower())
    s = re.sub(r'sla$', '', s)
    s = re.sub(r'research|technologies|technology|3d$', '', s)
    return re.sub(r'[^a-z0-9]', '', s)


def vendor_words(vendor_name, bundle_id):
    return {vendor_name.lower(), canonical_vendor(bundle_id)} | set(vendor_name.lower().split())


def is_hf(name):
    return bool(re.search(r'(?i)\bhf|high[- ]flow', name))


def same_model(machines, name, vendor_name, bundle_id, model_index):
    """The pack printers of the same model and nozzle as a printer preset of the source program, or None."""
    if machines is None or not hasattr(machines, 'find') or machines.find(name) is None:
        return None
    try:
        values, _ = machines.resolve(machines.find(name))
    except KeyError:
        return None
    model = values.get('printer_model')
    nozzle = values.get('nozzle_diameter')
    nozzle = num(nozzle[0] if isinstance(nozzle, list) and nozzle else nozzle)
    if not model or nozzle is None:
        return None
    key = (canonical_vendor(bundle_id), canonical_model(model, vendor_words(vendor_name, bundle_id)))
    hits = [rel for rel, n, hf in model_index.get(key, []) if n == nozzle and hf == is_hf(name)]
    return hits or None


def canonical_model(name, vendor_words):
    s = name.lower().replace('original ', '')
    for word in sorted(vendor_words, key=len, reverse=True):
        if word:
            s = s.replace(word, '')
    return re.sub(r'[^a-z0-9]', '', s)


def diff_settings(common, full):
    out = {}
    for group, values in full.items():
        if not isinstance(values, dict):
            if common.get(group) != values:
                out[group] = values
            continue
        for k, v in values.items():
            if common.get(group, {}).get(k, object()) != v:
                out.setdefault(group, {})[k] = v
    return out


def common_settings(settings_list):
    if not settings_list:
        return {}
    out = {}
    first = settings_list[0]
    for group, values in first.items():
        if not isinstance(values, dict):
            continue
        for k, v in values.items():
            if all(s.get(group, {}).get(k, object()) == v for s in settings_list[1:]):
                out.setdefault(group, {})[k] = v
    return out


def common_flat(dicts):
    if not dicts:
        return {}
    return {k: v for k, v in dicts[0].items() if all(d.get(k, object()) == v for d in dicts[1:])}


def common_block(blocks):
    """What every G-code block of a model shares: the plain fields, and each key of the dictionary fields."""
    out = {}
    first = blocks[0]
    for k, v in first.items():
        if isinstance(v, dict):
            same = {kk: vv for kk, vv in v.items()
                    if all(isinstance(b.get(k), dict) and b[k].get(kk, object()) == vv for b in blocks[1:])}
            if same:
                out[k] = same
        elif all(b.get(k, object()) == v for b in blocks[1:]):
            out[k] = v
    return out


def diff_block(common, block):
    out = {}
    for k, v in block.items():
        if isinstance(v, dict):
            own = {kk: vv for kk, vv in v.items() if common.get(k, {}).get(kk, object()) != vv}
            if own:
                out[k] = own
        elif common.get(k, object()) != v:
            out[k] = v
    return out


def build_models(w, index, printer_entries):
    """One file per printer model, with what its nozzles (or variants) share written once and, per variant, only what
    changes. Models that two sources both have are kept once: from the manufacturer's own bundle when there is one.
    Returns {printer entry path: 'model file#variant id'}."""
    refs = {}
    groups = collections.OrderedDict()  # canonical (vendor, model) -> [(vendor dict, model dict)]
    for v in index['vendors']:
        words = vendor_words(v['name'], v['id'])
        for m in v['models']:
            if not m['printers']:
                continue
            key = (m['technology'], canonical_vendor(v['id']), canonical_model(m['name'], words))
            groups.setdefault(key, []).append((v, m))
    # Printers without a model of their own get one each.
    in_model = {rel for v in index['vendors'] for m in v['models'] for rel in m['printers']}
    for v in index['vendors']:
        for rel in v['printers']:
            if rel not in in_model:
                e = printer_entries[rel]
                m = {'id': e['profile']['name'], 'name': e['profile']['name'], 'technology': e['technology'],
                     'family': '', 'variants': [], 'default_materials': [], 'assets': {}, 'printers': [rel]}
                v['models'].append(m)
                groups.setdefault((e['technology'], v['id'], rel), []).append((v, m))

    def preference(item):
        # The manufacturer's own bundle first, then a bundle from its own slicer (OFFICIAL_VENDORS), then the ones
        # Tisma Slicer converted from other programs; among them, the one with more printers.
        v, m = item
        derived = bool(re.match(r'^(Orca|CrealityPrint|ElegooSlicer|Cura|Belt|UVtools)_', v['id']))
        return (2 if derived else 1 if v['id'] in OFFICIAL_VENDORS else 0, -len(m['printers']))

    for key, items in groups.items():
        items.sort(key=preference)
        keep_v, keep_m = items[0]
        entries = [(rel, printer_entries[rel]) for rel in keep_m['printers']]
        variants = []
        seen = set()
        for rel, e in entries:
            vid = (e.get('variant') or '').strip()
            nozzle = e['profile']['settings'].get('machine', {}).get('nozzle_diameter')
            if not vid or vid == 'default':
                vid = str(nozzle) if nozzle is not None and len(entries) > 1 else 'default'
            if vid in seen:
                vid = e['profile']['name']
            seen.add(vid)
            variants.append((vid, nozzle, rel, e))
        # A printer of the same model from another source whose nozzle the kept model does not have becomes one more
        # variant (its profiles fit that nozzle, not the model's default one).
        extra = set()
        for v, m in items[1:]:
            for rel in m['printers']:
                e = printer_entries[rel]
                n = e['profile']['settings'].get('machine', {}).get('nozzle_diameter')
                hf = bool(re.match(r'(?i)hf', e.get('variant') or ''))
                if n is None or any(n2 == n and bool(re.match(r'(?i)hf', vid)) == hf for vid, n2, _, _ in variants):
                    continue
                vid = str(n) if not hf else 'HF' + str(n)
                if isinstance(n, list):  # several nozzles (Snapmaker U1 "0.4+0.6"): the source's variant name
                    vid = (e.get('variant') or '').strip() or vid
                if vid in seen:
                    vid = e['profile']['name']
                seen.add(vid)
                variants.append((vid, n, rel, e))
                extra.add(rel)
                w.stats['variants added from a second source (nozzle the model lacks)'] += 1
        common = common_settings([e['profile']['settings'] for _, _, _, e in variants])
        blocks = [e.get('gcode') for _, _, _, e in variants]
        common_gcode = common_block([g for g in blocks if g]) if all(blocks) else {}
        original_common = common_flat([e['original'] for _, _, _, e in variants])
        first = variants[0][3]
        path = w.path(os.path.dirname(os.path.dirname(keep_m['printers'][0])), 'models', slug(keep_m['name']) + '.json')
        default_variant = next((vid for vid, n, rel, e in variants if n == 0.4 and not re.match(r'(?i)hf', vid)),
                               variants[0][0])
        doc = {'format': 'tisma-pack-model', 'version': FORMAT_VERSION, 'technology': keep_m['technology'],
               'vendor': keep_v['name'], 'model': {'id': keep_m['id'], 'name': keep_m['name'],
                                                    'family': keep_m.get('family', ''),
                                                    **({'default_bed_type': keep_m['default_bed_type']}
                                                       if keep_m.get('default_bed_type') else {})},
               'assets': keep_m.get('assets', {}), 'license': first['license'], 'origin': first['origin'],
               'default_variant': default_variant,
               'common': {'settings': common}, 'variants': []}
        if keep_m.get('from_source_program'):
            doc['from_source_program'] = keep_m['from_source_program']
        if common_gcode:
            doc['common']['gcode'] = common_gcode
        for vid, nozzle, rel, e in variants:
            var = {'id': vid, 'nozzle': nozzle, 'name': e['profile']['name'],
                   'settings': diff_settings(common, e['profile']['settings']),
                   'defaults': e.get('defaults', {}), 'source_defaults': e.get('source_defaults', {})}
            if e.get('gcode'):
                own = diff_block(common_gcode, e['gcode'])
                if own:
                    var['gcode'] = own
            for k in ('not_converted', 'from_source_program', 'from_program_default', 'source_decisions'):
                if k in e:
                    var[k] = e[k]
            if rel in extra:
                # From the other source: its own license and origin.
                var['license'], var['origin'] = e['license'], e['origin']
            var['original'] = {k: v for k, v in e['original'].items() if original_common.get(k, object()) != v}
            doc['variants'].append(var)
            refs[rel] = path + '#' + vid
        doc['original_common'] = original_common
        merged = []
        for v, m in items[1:]:
            # The same printer from another source: its printers point at the variant with the same nozzle.
            for rel in m['printers']:
                if rel in extra:
                    continue
                e = printer_entries[rel]
                n = e['profile']['settings'].get('machine', {}).get('nozzle_diameter')
                hf = bool(re.match(r'(?i)hf', e.get('variant') or ''))
                match = next((vid for vid, n2, r2, e2 in variants if n2 == n and
                              bool(re.match(r'(?i)hf', vid)) == hf), default_variant)
                refs[rel] = path + '#' + match
            merged.append({'bundle': v['id'], 'model': m['name'], 'license': printer_entries[m['printers'][0]]['license'],
                           'origin': printer_entries[m['printers'][0]]['origin']})
            m['merged_into'] = path
            w.stats['models merged from a second source'] += 1
        if merged:
            doc['also_in'] = merged
        w.write(path, doc)
        keep_m['file'] = path
        keep_m['variants'] = [{'id': vid, 'nozzle': n} for vid, n, rel, e in variants]
        keep_m['default_variant'] = default_variant
        w.stats['models'] += 1
        w.stats['model variants'] += len(variants)
    for v in index['vendors']:
        for m in v['models']:
            m.pop('printers', None)
        v['models'] = [m for m in v['models'] if 'file' in m]
        own = 'vendors/%s/' % slug(v['id'])
        # Its variants, also those a printer of another source added to one of its models.
        v['printers'] = sorted({ref for ref in refs.values() if ref.startswith(own)})
    return refs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('profiles')
    ap.add_argument('out')
    ap.add_argument('--source-commit', default='')
    ap.add_argument('--cura-materials', metavar='REPOSITORY=DIR',
                    help="a checkout of UltiMaker's fdm_materials, for the preferred material of the Cura printers")
    ap.add_argument('--bundle-origins', metavar='bundles.json',
                    help='where each bundle of the folder came from (tools/fetch_sources.py writes it), for the '
                         'sources named in index.json')
    ap.add_argument('--uvtools', help='a checkout of UVtools, for its resin printer profiles')
    ap.add_argument('--uvtools-commit', default='')
    ap.add_argument('--upstream', action='append', metavar='REPOSITORY=DIR',
                    help='a checkout of a program that Tisma Slicer converted bundles from, at the commit the bundles '
                         'name (e.g. https://github.com/SoftFever/OrcaSlicer=orca), for each printer\'s own G-code')
    ap.add_argument('--source-config', action='append', metavar='DIALECT=PrintConfig.cpp',
                    help="a source program's PrintConfig.cpp, for the defaults of the options its G-code uses")
    ap.add_argument('--filament-gcode-from-bundle', dest='filament_gcode_from_source', action='store_false',
                    help="the OrcaSlicer family's filament G-code from Tisma Slicer's bundle, as before, instead of "
                         "the source program")
    ap.add_argument('--tisma-converter', help="Tisma Slicer's tools/profiles/convert_orca_profiles.py (at the bundles' "
                                              "commit, with its src/libslic3r): which presets it merged into one")
    ap.add_argument('--prusa-config', help="PrusaSlicer's PrintConfig.cpp (Tisma Slicer's, at the bundles' commit), "
                                           "for the types of the values in the G-code blocks")
    ap.add_argument('--official-bundle', action='append', default=[], metavar='BUNDLE.ini=REPLACED[,REPLACED]',
                    help="a bundle that Tisma Slicer's converter made from the manufacturer's own slicer, in place of "
                         "the models it has of the bundles REPLACED (e.g. BambuStudio_BBL.ini=Orca_BBL): sources.json, "
                         "\"official\"")
    args = ap.parse_args()
    if args.bundle_origins:
        BUNDLE_ORIGINS.update(json.load(open(args.bundle_origins, encoding='utf-8')))
    if args.prusa_config:
        OPTION_TYPES.update(translation.option_types(args.prusa_config))
        defaults = upstream.program_defaults(args.prusa_config)
        PRUSA_GCODE_DEFAULTS.update({k: defaults[k] for k in PRINTER_KEYS if defaults.get(k)})
    program_defaults = {}
    for spec in args.source_config or []:
        dialect, _, path = spec.partition('=')
        program_defaults[dialect] = upstream.program_defaults(path)
        if args.prusa_config:
            VALUE_NAMES[dialect] = upstream.value_names(path, args.prusa_config)
    sources = Sources(args.upstream)
    keys_seen = collections.defaultdict(set)  # kind -> source keys of the bundles (PrusaSlicer names)
    renames = translation.Renames()  # the other dialects' names, from the same presets

    # bundle path -> the bundle it replaces (the first) ; more replaced bundles: replaced_also
    official, replaced_also = {}, collections.defaultdict(list)
    for x in args.official_bundle:
        path, _, gone = x.rpartition('=')
        names = gone.split(',')
        official[path] = names[0]
        replaced_also[path] = names[1:]
    paths = [os.path.join(args.profiles, f) for f in os.listdir(args.profiles) if f.endswith('.ini')] + list(official)
    bundles = [Bundle(p) for p in sorted(paths, key=os.path.basename)]
    by_id = {b.id: b for b in bundles}
    by_path = {b.path: b for b in bundles}
    for b in bundles:
        program = converted_from(b.path)
        if program:
            BUNDLE_PROGRAM[b.id] = program
    early_stats = collections.Counter()
    for b in bundles:
        leave_out_printers(b, early_stats)
    for path, gone in sorted(official.items()):
        # The manufacturer's models replace the same models of the replaced bundles; their other models stay.
        for name in [gone] + replaced_also[path]:
            replace_models(by_id[name], by_path[path], early_stats)
    replaced_ids = set(official.values()) | {n for names in replaced_also.values() for n in names}
    bundles = [b for b in bundles if b.models or b.id not in replaced_ids]
    for b in bundles:
        if b.path in official:
            OFFICIAL_VENDORS[b.id] = canonical_vendor(b.vendor.get('name', b.id))
    replaced_repo = {}  # official bundle -> repository of the bundle it replaces
    for path, gone in official.items():
        src = upstream.bundle_source(os.path.join(args.profiles, gone + '.ini'))
        if src:
            replaced_repo[path] = src[1]
    if args.uvtools:
        bundles += uvtools_bundles(args.uvtools)
    cura_reader = next((s[3] for s in (sources.of(b, early_stats) for b in bundles if b.id.startswith('Cura_'))
                        if s and s[3]), None)
    if args.cura_materials and cura_reader:
        repository, _, folder = args.cura_materials.partition('=')
        add_cura_materials(bundles, cura_reader, folder, repository, Sources([args.cura_materials]).repos[
            repository.rstrip('/')][1], early_stats)
    everything = {}
    for b in bundles:
        for key, values in b.sections.items():
            everything.setdefault(key, values)

    # The variables that the filaments' own G-code uses (the bundles' text), for the printers' values.
    filament_names = set()
    for (kind, _), values in everything.items():
        if kind == 'filament':
            for key in FILAMENT_KEYS:
                if values.get(key):
                    filament_names.update(n for n, local in gcode_variables.variables(
                        filament_gcode_text(values[key]) or '')
                                          if not local)

    w = Writer(args.out)
    w.stats.update(early_stats)
    index = {'format': 'tisma-profile-pack', 'version': FORMAT_VERSION,
             'generated': generated_time(),
             'source': {'program': 'Tisma Slicer', 'repository':
                        'https://github.com/adriangrochi-code/Nuevo-slicer-basado-en-prusa-',
                        'commit': args.source_commit, 'directory': 'resources/profiles'},
             'license': 'AGPL-3.0-or-later', 'vendors': []}
    index['other_sources'] = []
    if BUNDLE_ORIGINS:
        # The profiles are the original programs'; of Tisma Slicer only the conversion tools, the option
        # definitions and the bundles it wrote itself are used.
        index['source']['directory'] = 'tools/profiles src/libslic3r'
        index['source']['role'] = 'conversion tools and option definitions'
        index['source']['own_bundles'] = sorted(BUNDLE_ORIGINS.get('tisma_slicer', []))
        program = BUNDLE_ORIGINS.get('program', {})
        by_repository = collections.defaultdict(dict)
        for bundle, origin in sorted(BUNDLE_ORIGINS.get('prusaslicer', {}).items()):
            by_repository[(origin['repository'], origin['commit'])][bundle] = origin['config_version']
        for (repository, commit), versions in sorted(by_repository.items()):
            index['other_sources'].append({'program': 'PrusaSlicer', 'program_version': program.get('version', ''),
                                           'repository': repository, 'commit': commit, 'directory': '',
                                           'bundles': versions})
    if args.uvtools:
        index['other_sources'].append({'program': 'UVtools', 'repository': 'https://github.com/sn4k3/UVtools',
                                       'commit': args.uvtools_commit, 'directory': 'PrusaSlicer'})
    if CURA_MATERIAL_SOURCE:
        used = next(iter(CURA_MATERIAL_SOURCE.values()))
        index['other_sources'].append({'program': 'UltiMaker Cura materials', 'repository': used['repository'],
                                       'commit': used['commit'], 'directory': ''})
    if not index['other_sources']:
        del index['other_sources']
    all_printers = []  # (config, entry id) of every FDM printer, for the generic (template) bundles
    other_diameter = {}  # printer entry path -> (its filament diameter in mm, the program its bundle comes from)
    all_sla = []  # the same for resin printers: resin materials name their printers by keywords of any bundle
    deferred = []
    printer_ids = {}  # entry path -> number, its place in index['printers']
    compat_sets = {}  # tuple of printer numbers -> set number
    printer_entries = {}  # written last, with their defaults resolved to pack entries
    printer_names = {}  # (bundle, name) -> entry path
    model_index = {}  # (canonical vendor, canonical model) -> [(entry path, nozzle, high flow)], FFF
    by_name = {}  # (kind, bundle or None, name) -> (entry path, compatible set number)
    split_of = collections.defaultdict(list)  # first entry of a print split by nozzle -> [(entry path, set)] of all

    for b in bundles:
        lic, origin = license_of(b.id)
        vendor_name = b.vendor.get('full_name') or b.vendor.get('name') or b.id
        vdir = os.path.join('vendors', slug(b.id))
        vendor = {'id': b.id, 'name': vendor_name, 'license': lic, 'origin': origin,
                  'config_version': b.vendor.get('config_version', ''), 'models': [], 'printers': [],
                  'filaments': [], 'prints': [], 'resins': [], 'resin_prints': []}
        if b.id in BUNDLE_ORIGINS.get('prusaslicer', {}):
            # The exact file of Prusa's repository that this vendor is a copy of.
            vendor['source'] = {k: BUNDLE_ORIGINS['prusaslicer'][b.id][k] for k in ('repository', 'commit', 'file')}
        printers = []
        for (kind, name), values in b.sections.items():
            if kind != 'printer' or name.startswith('*'):
                continue
            try:
                c = b.flat(kind, name, everything)
            except KeyError as e:
                w.stats['broken'] += 1
                continue
            sla = c.get('printer_technology', 'FFF').upper() == 'SLA'
            block = None if sla else printer_gcode(b, name, c, everything, sources, w.stats, filament_names)
            if sla:
                settings, used = map_resin_printer(c)
            else:
                settings, used = map_printer(c, engine_texts(block, c))
            match = c
            filled = []
            defaulted = []  # profile keys given by the source program's default (entry "from_program_default")
            source = (block or {}).get('values', {})
            given = source.get('nozzle_diameter')
            variant = num(c.get('printer_variant'))
            if not sla and 'nozzle_diameter' not in c and given:
                # The bundle lost the nozzle; its source program gives it.
                nozzle = num(given[0] if isinstance(given, list) else given)
                put(settings, 'machine', 'nozzle_diameter', nozzle)
                match = dict(c, nozzle_diameter=str(clean_num(nozzle)))
                filled.append('machine.nozzle_diameter')
                w.stats['printer nozzle from the source program'] += 1
            elif not sla and 'nozzle_diameter' not in c and variant and 0.1 <= variant <= 3:
                # No nozzle, but the bundle's variant of the printer is its nozzle ("0.4").
                put(settings, 'machine', 'nozzle_diameter', variant)
                match = dict(c, nozzle_diameter=str(clean_num(variant)))
                filled.append('machine.nozzle_diameter')
                w.stats['printer nozzle from its variant'] += 1
            height = num(source.get('printable_height'))
            if not sla and 'max_print_height' not in c and height:
                # The bundle lost the height; its source program gives it.
                put(settings, 'machine', 'max_height', height)
                filled.append('machine.max_height')
                w.stats['printer height from the source program'] += 1
            decided = {}
            bed = None if sla else bed_from_source(b, c, sources)
            if bed:
                full, _ = map_printer(dict(c, bed_shape=bed[0]), engine_texts(block, c))
                put(settings, 'machine', 'bed', full['machine']['bed'])
                filled.append('machine.bed')
                decided['machine.bed'] = bed[1]
                w.stats["printer bed from the manufacturer's slicer (owner's decision)"] += 1
            source_flavor = block.pop('flavor', None) if block else None
            if not sla and source_flavor == CURA_MARLIN and \
                    settings.get('machine', {}).get('flavor') in ('marlin', 'marlin_legacy'):
                # Cura's "RepRap (Marlin/Sprinter)" does not say which Marlin: Marlin 2 by default, and both to
                # choose from (owner's decision of 2026-11-11, spec PF15).
                if settings['machine']['flavor'] != 'marlin':
                    settings['machine']['flavor'] = 'marlin'
                    filled.append('machine.flavor')
                settings['machine']['flavor_choices'] = ['marlin_legacy', 'marlin']
                filled.append('machine.flavor_choices')
                w.stats['printer with both Marlin to choose from (Cura)'] += 1
            if not sla and block and block.get('origin') == 'source_program' and block['dialect'] != 'cura':
                # Other machine values the bundle lost (the per-axis limits of every OrcaSlicer-family printer, and
                # most of the values of a few): translated from the source program's preset, as the bundle would
                # have them.
                conv, whole = None, source
                if args.tisma_converter and sources.bases.get(b.path):
                    machines = upstream.OrcaVendor(sources.bases[b.path], kind='machine')
                    key = machines.find(block['source']['preset'])
                    if key:
                        conv = tisma_converter(args.tisma_converter, os.path.dirname(sources.bases[b.path]))
                        whole = machines.resolve(key)[0]
                lost = lost_values('printer', c, whole, block['dialect'], conv,
                                   num(c.get('nozzle_diameter', '').split(',')[0]) or 0.4)
                if lost:
                    full, _ = map_printer(dict(c, **lost), engine_texts(block, dict(c, **lost)))
                    full.pop('_notes', None)
                    filled += fill_lost(settings, full)
                    if any(p not in ('machine.nozzle_diameter', 'machine.max_height') for p in filled):
                        w.stats['printer values from the source program'] += 1
            if not sla and 'flavor' not in settings.get('machine', {}):
                # After the values the bundle lost were filled from the source program: no section of the bundle
                # and no preset of the source program states the firmware. The program then uses its default
                # (PROGRAM_DEFAULT_FLAVOR), and so does the pack instead of leaving it to the engine's own.
                program = (sources.of(b, w.stats) or ('prusaslicer',))[0]
                default = PROGRAM_DEFAULT_FLAVOR.get(program)
                if default:
                    put(settings, 'machine', 'flavor', translation.FLAVORS[default])
                    defaulted.append('machine.flavor')
                    w.stats["printer firmware from the program's default (%s)" % program] += 1
            notes = settings.pop('_notes', {})
            rel = w.path(vdir, 'printers', slug(name) + '.json')
            entry = {'format': 'tisma-pack-entry', 'version': FORMAT_VERSION,
                     'technology': 'sla' if sla else 'fff', 'vendor': vendor_name,
                     'model': c.get('pack_model', c.get('printer_model', '')), 'variant': c.get('printer_variant', ''),
                     'profile': {'format': 'tisma-profile', 'version': 1, 'kind': 'printer', 'name': name,
                                 'settings': settings},
                     'defaults': {'filament': split_list(c.get('default_filament_profile', ''))
                                  if c.get('default_filament_profile') else [],
                                  # Without the quotes some bundles write: "0.20mm NORMAL @Papapiu".
                                  'print': translation.typed(c.get('default_print_profile', '') or
                                                             c.get('default_sla_print_profile', ''), 'coString'),
                                  'resin': translation.typed(c.get('default_sla_material_profile', ''),
                                                             'coString')},
                     'license': lic, 'origin': origin, 'original': c}
            if filled:
                entry['from_source_program'] = filled
            if defaulted:
                entry['from_program_default'] = defaulted
            if decided:
                entry['source_decisions'] = decided
            if block:
                entry['gcode'] = block
            if notes:
                entry['not_converted'] = notes
                for k, why in notes.items():
                    w.stats['%s not converted (%s)' % (k, why.split(':')[0])] += 1
            keys_seen['printer_sla' if sla else 'printer'].update(c)
            for k in c:
                if k not in used:
                    w.unmapped['printer_sla' if sla else 'printer'][k] += 1
            printer_entries[rel] = entry
            vendor['printers'].append(rel)
            printer_ids[rel] = len(printer_ids)
            printer_names[(b.id, name)] = rel
            if not sla:
                mid = c.get('pack_model', c.get('printer_model', ''))
                words = vendor_words(vendor_name, b.id)
                model_index.setdefault((canonical_vendor(b.id), canonical_model(
                    b.models.get(mid, {}).get('name', mid) or name, words)), []).append(
                    (rel, num(match.get('nozzle_diameter')), is_hf(name)))
            if block and block.get('origin') == 'source_program' and block['dialect'] != 'cura':
                sources.names[(block['source']['repository'], block['source']['preset'])] = rel
                if b.path in replaced_repo:
                    # The same printer in the program of the bundle it replaces (OrcaSlicer's filament library names
                    # Bambu Lab's printers by OrcaSlicer's presets).
                    sources.names.setdefault((replaced_repo[b.path], block['source']['preset']), rel)
                sources.matched.add(b.path)
                if block.get('values'):
                    renames.add(block['dialect'], 'printer', block['values'], c)
            elif block and block.get('origin') == 'source_program' and block['dialect'] == 'cura' and \
                    sources.of(b, w.stats):
                # A bundle converted from Cura: its values against the definition's, for the names table. A
                # PrusaSlicer bundle printer given Cura's G-code (GCODE_FROM_CURA_DEFINITION) is not compared: its
                # values are the bundle's own, not a conversion of Cura's.
                defs = sources.of(b, w.stats)[3]
                values, _, _ = defs.resolve(block['source']['preset'])
                renames.add('cura', 'printer', {k: dv for k, (dv, ex) in values.items()
                                                if dv is not None and ex is None}, c)
            elif block and block.get('origin') == 'converted_bundle':
                sources.unmatched.add(b.path)
            printers.append((match, rel, sla))
            (all_sla if sla else all_printers).append((match, rel))
            if not sla:
                diameter = printer_filament_diameter(b, c, cura_reader, everything)
                if diameter:
                    other_diameter[rel] = (diameter, bundle_family(b.id))
            w.stats['sla printers' if sla else 'printers'] += 1

        base = sources.bases.get(b.path) if sources.of(b, w.stats) else None
        for mid, m in b.models.items():
            model = {'id': mid, 'name': m.get('name', mid), 'technology': m.get('technology', 'FFF').lower(),
                     'family': m.get('family', ''), 'variants': [x.strip() for x in m.get('variants', '').split(';')
                                                               if x.strip()],
                     'default_materials': [x.strip() for x in m.get('default_materials', '').split(';')
                                           if x.strip()]}
            assets = {}
            for key in ('bed_model', 'bed_texture', 'thumbnail'):
                folder = os.path.join(os.path.dirname(b.path), b.id)  # the bundle's own pictures, next to it
                f = asset_file(folder, m.get(key) or (mid + '_thumbnail.png' if key == 'thumbnail' else ''))
                src = os.path.join(folder, f) if f else ''
                if f and os.path.isfile(src):
                    rel = os.path.join(vdir, 'assets', f)
                    os.makedirs(os.path.dirname(os.path.join(args.out, rel)), exist_ok=True)
                    shutil.copyfile(src, os.path.join(args.out, rel))
                    assets[key] = rel
            filled = model_from_source(model, assets, base, mid, args.out, vdir) if base else []
            if 'bed_model' not in assets:
                filled += cura_bed(model, assets, mid, printers, printer_entries, sources, b, args.out, vdir, w.stats)
            if filled:
                model['from_source_program'] = filled
                w.stats['models with values from the source program'] += 1
            model['assets'] = assets
            model['printers'] = [rel for c, rel, sla in printers if c.get('pack_model', c.get('printer_model')) == mid]
            vendor['models'].append(model)

        deferred.append((b, vendor, printers, vdir, lic, origin))
        index['vendors'].append(vendor)

    by_kind = collections.defaultdict(list)  # kind -> [(bundle, entry path, compatible set number)]
    print_configs = {}  # (bundle, print entry path) -> (name, its values), for the filaments for some prints only
    print_limited = []  # (bundle, filament entry path, entry, its values) of the filaments for some prints only
    material_of = {}  # filament entry path -> its material type (PLA, PETG…)
    temperature_of = {}  # filament entry path -> its nozzle temperature, degrees C

    def compat_id(compatible):
        if compatible is None:
            return None
        key = tuple(sorted(printer_ids[r] for r in compatible))
        return compat_sets.setdefault(key, len(compat_sets))

    # Filaments, prints and resins, once every printer is known (the template bundles fit printers of all vendors).
    # The variables that the printers' own G-code uses, by dialect: the filament values the source program has for
    # them go with each filament (source_values).
    template_variables = collections.defaultdict(set)
    template_variables_filaments = collections.defaultdict(set)  # dialect -> variables of the filaments' own G-code
    for entry in printer_entries.values():
        g = entry.get('gcode') or {}
        for t in (g.get('templates') or {}).values():
            for text in (t if isinstance(t, list) else [t]):
                if text:
                    template_variables[g.get('dialect')].update(n for n, local in gcode_variables.variables(text)
                                                                if not local)

    merged_lists = {}  # source vendor folder reader -> upstream.merged_compatible
    merged_names = {}  # source vendor folder reader -> {preset name: the names of its merge group}
    synthetic = add_source_prints(deferred, sources, everything, merged_lists, args.tisma_converter, w.stats)
    for b, vendor, printers, vdir, lic, origin in deferred:
        generic = b.id in ('Templates',) or not printers
        targets = [(c, rel) for c, rel in all_printers] if generic else [(c, rel) for c, rel, sla in printers]
        sla_targets = all_sla
        for (kind, name), values in b.sections.items():
            if name.startswith('*') or kind not in ('filament', 'print', 'sla_material', 'sla_print'):
                continue
            try:
                c = b.flat(kind, name, everything)
            except KeyError:
                w.stats['broken'] += 1
                continue
            cond = compile_condition(c.get('compatible_printers_condition', ''))
            listed = [x for x in split_list(c.get('compatible_printers', '')) if x] \
                if c.get('compatible_printers', '').strip() else []
            pool = sla_targets if kind.startswith('sla') else [t for t in targets]
            src = sources.of(b, w.stats) if kind in ('filament', 'print') else None
            straight = b.path in sources.matched or (not printers and b.path not in sources.unmatched)
            vendor_presets = sources.presets(b, 'process' if kind == 'print' else 'filament') \
                if src and straight else None
            from_source = upstream.orca_compatible(vendor_presets, name) if vendor_presets else None
            if from_source:
                source_values = vendor_presets.resolve(from_source[0])[0]
                if (b.id, kind, name) not in synthetic:  # made from these values: no sample of the bundle's names
                    renames.add(src[0], kind, source_values, c)
            else:
                source_values = None
            if from_source and from_source[1]:
                # The source program's list, inherited from the parents like any other value (Tisma Slicer's bundle
                # writes it empty in a preset that only inherits it, or with printers the source does not name).
                # The source program lets a profile fit printers of other vendors. With the printers of the presets
                # Tisma Slicer merged into this one (the same base name and values: "0.20mm Standard @BBL X1C" is
                # kept as "0.20mm Standard @BBL P1P").
                if vendor_presets not in merged_lists:
                    merge_key = tisma_merge_key(args.tisma_converter, kind, src, vendor_presets)
                    merged_lists[vendor_presets] = upstream.merged_compatible(vendor_presets, merge_key)
                    merged_names[vendor_presets] = {n: names for names, _ in
                                                    upstream.merged_groups(vendor_presets, merge_key) for n in names}
                listed_source = merged_lists[vendor_presets].get(from_source[0]) or from_source[1]
                if len(listed_source) > len(from_source[1]):
                    w.stats['%s compatible printers of merged presets' % kind] += 1
                wanted = set()
                for x in listed_source:
                    hit = sources.names.get((src[1], x)) or printer_names.get((b.id, x))
                    if hit is None:
                        # Tisma Slicer keeps a model that two sources have once, from the maker's own bundle: the
                        # printer of the same model and nozzle there (the rule build_models merges models by).
                        hit = same_model(src[3], x, vendor['name'], b.id, model_index)
                        if hit:
                            w.stats['%s compatible printer matched by model and nozzle' % kind] += 1
                    if hit:
                        wanted.update(hit if isinstance(hit, list) else [hit])
                compatible = [rel for pc, rel in all_printers if rel in wanted]
                pool = all_printers
                w.stats['%s compatible printers from the source program' % kind] += 1
            elif listed:
                wanted = {printer_names.get((b.id, x)) for x in listed}
                compatible = [rel for pc, rel in pool if rel in wanted]
            elif cond is None:
                compatible = None
                w.stats['conditions not understood'] += 1
            else:
                compatible = [rel for pc, rel in pool if cond(pc)]
            if kind == 'filament' and generic and compatible:
                # A shared filament (OrcaSlicer's library, PrusaSlicer's templates) of another diameter than the
                # printer's: Cura never offers it (cura/Machines/VariantNode.py compares the rounded diameters),
                # and no program offers another program's. Where the printer and the filament are of the same
                # program, it stays as that program has it.
                own = num((split_list(c.get('filament_diameter', '')) or [None])[0], FILAMENT_DIAMETER_DEFAULT_MM)
                family = bundle_family(b.id)
                fitting = [rel for rel in compatible if rel not in other_diameter or
                           other_diameter[rel][1] == family or round(other_diameter[rel][0]) == round(own)]
                if len(fitting) < len(compatible):
                    w.stats['shared filaments not offered to printers of another diameter'] += 1
                compatible = fitting
            if compatible is not None and not compatible:
                # Fits no printer, in the pack or in its source program (a condition no printer meets, or a list of
                # printers that are not there): left out, and listed in stats.json.
                w.stats['%s left out: fits no printer' % kind] += 1
                w.left_out.append({'kind': kind, 'bundle': b.id, 'name': name,
                                   'condition': c.get('compatible_printers_condition', ''),
                                   'printers': c.get('compatible_printers', '')})
                if from_source and from_source[1]:
                    # The printers the source program names, none of them in the pack.
                    w.left_out[-1]['source_printers'] = from_source[1]
                continue
            # A print for printers with several nozzles whose source widths are a percent of each one's nozzle
            # (OrcaSlicer's line_width = 105%): one entry per nozzle, each with that nozzle's widths in mm, as the
            # source program computes them for each printer. Otherwise one entry.
            plan = [(compatible, None, name, source_values)]
            kept_name = name
            if kind == 'filament' and compatible and from_source and from_source[1] and \
                    vendor_presets in merged_names:
                # The format conversion keeps one filament for several of the source program that are equal in the
                # values it converts. They may still differ in values it drops (the pressure advance: "Anycubic PLA
                # @Anycubic Kobra 2 Plus" 0.04 and enabled, kept as the Kobra 2 Max's, 0.02 and disabled): each one
                # that differs from the kept one is its own entry again, with its own name, values and printers.
                def essence(preset):
                    values = vendor_presets.resolve(preset)[0]
                    return {k: v for k, v in values.items() if k not in PRESET_IDENTITY_KEYS}

                def printers_named(listed_names):
                    found = set()
                    for x in listed_names:
                        hit = sources.names.get((src[1], x)) or printer_names.get((b.id, x)) or \
                            same_model(src[3], x, vendor['name'], b.id, model_index)
                        if hit:
                            found.update(hit if isinstance(hit, list) else [hit])
                    return found

                kept_values = essence(from_source[0])
                # Each preset keeps the printers it names itself, as in the source program. Two of a group may name
                # the same printer ("Snapmaker PLA-CF @U1" lists every U1 nozzle and "@U1 0.4 nozzle" the 0.4 one):
                # that printer then has both filaments, as it does in the program. The kept entry is for its own
                # printers and for those of the presets that are equal to it.
                kept_printers = printers_named(from_source[1])
                separate = []
                for member in merged_names[vendor_presets].get(from_source[0], []):
                    if member == from_source[0]:
                        continue
                    own = printers_named(upstream.orca_compatible(vendor_presets, member)[1])
                    if essence(member) == kept_values:
                        kept_printers |= own
                        continue
                    rels = [rel for rel in compatible if rel in own]
                    if rels:
                        separate.append((rels, None, member, vendor_presets.resolve(member)[0]))
                if separate:
                    rest = [rel for rel in compatible if rel in kept_printers]
                    plan = ([(rest, None, name, source_values)] if rest else []) + separate
                    w.stats['filaments separated from a merged one (their source values differ)'] += len(separate)
            if kind == 'print' and compatible and source_values and args.tisma_converter and \
                    print_nozzle(name, c, compatible, pool)[0] is None:
                by_nozzle = collections.defaultdict(list)
                for pc, prel in pool:
                    if prel in compatible:
                        by_nozzle[num(dict(pc).get('nozzle_diameter'))].append(prel)
                conv0 = tisma_converter(args.tisma_converter, os.path.dirname(vendor_presets.folder))
                if len(by_nozzle) > 1 and None not in by_nozzle and any(
                        k.endswith('extrusion_width') for n in by_nozzle
                        for k in source_over_bundle('print', c, source_values, conv0, n)):
                    plan = [(rels, n, name, source_values) for n, rels in sorted(by_nozzle.items())]
                    w.stats['prints split by nozzle (widths in % of the nozzle in the source)'] += 1
            for compatible, split_nozzle, name, source_values in plan:
                nozzle, nozzle_from = None, None
                if kind == 'print':
                    nozzle, nozzle_from = (split_nozzle, 'split') if split_nozzle else \
                        print_nozzle(name, c, compatible, pool)
                    if nozzle_from:
                        w.stats['print nozzle from ' + nozzle_from] += 1
                if kind == 'filament':
                    settings, used = map_filament(c)
                    pk, folder, group = 'filament', 'filaments', 'filaments'
                elif kind == 'print':
                    settings, used = map_print(c, nozzle)
                    pk, folder, group = 'print', 'prints', 'prints'
                elif kind == 'sla_material':
                    settings, used = map_resin_material(c)
                    pk, folder, group = 'resin', 'resins', 'resins'
                else:
                    settings, used = map_resin_print(c)
                    pk, folder, group = 'resin_print', 'resin_prints', 'resin_prints'
                over, kept = {}, {}
                if kind in ('filament', 'print') and source_values and args.tisma_converter:
                    conv1 = tisma_converter(args.tisma_converter, os.path.dirname(vendor_presets.folder))
                    over = source_over_bundle(kind, c, source_values, conv1, nozzle, kept)
                    if over:
                        # The bundle has another value than the source program: the source's (the profile behaves as
                        # there), listed in the entry and in stats.json.
                        cc = dict(c, **{k: v[1] for k, v in over.items()})
                        settings, used = map_filament(cc) if kind == 'filament' else map_print(cc, nozzle)
                        w.stats['%s values of the source program over the bundle\'s' % kind] += len(over)
                keys_seen[kind].update(c)
                for k in c:
                    if k not in used:
                        w.unmapped[kind][k] += 1
                rel = w.path(vdir, folder, slug(name + (' %gmm' % split_nozzle if split_nozzle else '')) + '.json')
                entry = {'format': 'tisma-pack-entry', 'version': FORMAT_VERSION,
                         'technology': 'sla' if kind.startswith('sla') else 'fff', 'vendor': vendor['name'],
                         'profile': {'format': 'tisma-profile', 'version': 1, 'kind': pk, 'name': name,
                                     'settings': settings},
                         'compatible': compat_id(compatible), 'generic': generic,
                         'license': lic, 'origin': origin, 'original': c}
                if over:
                    entry['source_over_bundle'] = {k: {'bundle': a, 'source': b2} for k, (a, b2) in over.items()}
                    w.over.extend({'profile': rel, 'key': k, 'bundle': a, 'source': b2} for k, (a, b2) in over.items())
                if kept:
                    # Left as the bundle has them although the source program differs (the engine refuses the source's).
                    entry['kept_from_bundle'] = {k: {'bundle': a, 'source': b2} for k, (a, b2) in kept.items()}
                if kind == 'filament':
                    # With the source program's values over the bundle's, as the settings.
                    mc = dict(c, **{k: v[1] for k, v in over.items()})
                    entry['material'] = {'type': first_text(mc.get('filament_type')),
                                         'vendor': first_text(mc.get('filament_vendor')),
                                         'density': num(mc.get('filament_density')),
                                         'cost_per_kg': num(mc.get('filament_cost')),
                                         'colour': first_text(mc.get('filament_colour')),
                                         'soluble': flag(mc.get('filament_soluble', '0'))}
                if (b.id, name) in CURA_MATERIAL_SOURCE and kind == 'filament':
                    entry['license'], entry['origin'] = 'CC0-1.0', 'UltiMaker Cura materials'
                    entry['source_material'] = CURA_MATERIAL_SOURCE[(b.id, name)]
                if kind == 'print' and nozzle:
                    entry['nozzle'] = nozzle
                if (b.id, kind, name) in synthetic:
                    # Not in Tisma Slicer's bundle: converted here from the source program's preset, by Tisma Slicer's
                    # own converter.
                    entry['from_source_program'] = ['*']
                    entry['source_preset'] = synthetic[(b.id, kind, name)]
                    w.stats['%s converted from the source program (not in the bundle)' % kind] += 1
                conv = tisma_converter(args.tisma_converter, os.path.dirname(vendor_presets.folder)) \
                    if source_values and args.tisma_converter else None
                lost = lost_values(kind, c, source_values, src[0], conv, (nozzle or 0.4) if kind == 'print' else 0.4) \
                    if source_values and kind in ('filament', 'print') else None
                if lost:
                    # Values the bundle lost and the source program's preset gives: translated as the bundle would have
                    # them.
                    given = dict(c, **{k: v[1] for k, v in over.items()}, **lost)
                    full, _ = map_filament(given) if kind == 'filament' else map_print(given, nozzle)
                    filled = fill_lost(settings, full)
                    if filled:
                        entry.setdefault('from_source_program', []).extend(filled)
                        w.stats['%s values from the source program' % kind] += 1
                    if kind == 'filament':
                        for field, key in (('type', 'filament_type'), ('vendor', 'filament_vendor'),
                                           ('colour', 'filament_colour')):
                            if key in lost and not entry['material'][field]:
                                entry['material'][field] = first_text(lost[key])
                                entry.setdefault('from_source_program', []).append('material.' + field)
                        for field, key in (('density', 'filament_density'), ('cost_per_kg', 'filament_cost')):
                            if key in lost and entry['material'][field] is None:
                                entry['material'][field] = num(lost[key])
                                entry.setdefault('from_source_program', []).append('material.' + field)
                if kind == 'print' and src and not settings.get('gcode', {}).get('object_labels'):
                    mine = [pc for pc, prel in pool if compatible is None or prel in compatible]
                    labels = default_object_labels(source_values, mine, excludes_objects_by_default(sources, src[1]))
                    if labels:
                        settings.setdefault('gcode', {})['object_labels'] = labels
                        entry['from_program_default'] = ['gcode.object_labels']
                        w.stats["print object labels from the program's default"] += 1
                if kind == 'filament' and not settings.get('machine', {}).get('filament_diameter'):
                    settings.setdefault('machine', {})['filament_diameter'] = clean_num(FILAMENT_DIAMETER_DEFAULT_MM)
                    entry['from_program_default'] = ['machine.filament_diameter']
                    w.stats["filament diameter from the program's default"] += 1
                if kind == 'filament':
                    fblock = filament_gcode(b, name, c, everything, sources, w.stats)
                    own = source_filament_gcode(src, from_source, source_values) \
                        if source_values and args.filament_gcode_from_source else None
                    if own:
                        # The filament's own G-code as the source program has it, in its dialect (Tisma Slicer's
                        # bundle renames only some of its variables).
                        fblock = own
                        entry['gcode'] = own
                        template_variables_filaments[src[0]].update(template_names(own['templates']))
                        w.stats['filament G-code from the source program (%s)' % src[0]] += 1
                    elif source_values and args.filament_gcode_from_source and \
                            any(k in source_values for k in ('filament_start_gcode', 'filament_end_gcode')):
                        # The source program has no filament G-code for it (empty): none, not the bundle's text.
                        fblock = None
                        w.stats['filament without G-code in the source program (%s)' % src[0]] += 1
                    if not source_values:
                        # A PrusaSlicer-format filament: its own values for the variables of the machines' G-code and of
                        # its own.
                        names = template_variables.get('prusaslicer', set()) | \
                            template_names((fblock or {}).get('templates') or {})
                        given = bundle_values({}, c, names)
                        if given:
                            entry['source_values'] = {'dialect': 'prusaslicer', 'preset': name, 'values': given}
                            w.stats['filaments with source_values (prusaslicer)'] += 1
                    wanted = (template_variables.get(src[0], set()) | PROGRAM_WRITTEN_FILAMENT_KEYS |
                              template_names((own or {}).get('templates') or {})) \
                        if src and source_values else None
                    if wanted:
                        given = {k: v for k, v in sorted(source_values.items()) if k in wanted}
                        if given:
                            # The filament's values in the source program for the variables of the machines' G-code
                            # (Tisma Slicer's bundle does not keep all of them).
                            entry['source_values'] = {'dialect': src[0], 'values': given,
                                                      'preset': name if name != kept_name else from_source[0]}
                            entry['source_values'] = {k: entry['source_values'][k]
                                                      for k in ('dialect', 'preset', 'values')}
                            w.stats['filaments with source_values (%s)' % src[0]] += 1
                    if fblock:
                        entry['gcode'] = fblock
                if kind == 'print' and src and source_values:
                    # The print's values in the source program that the engine needs by the program's own names: the
                    # machine G-code's variables that the bundle keeps under PrusaSlicer names or not at all
                    # (outer_wall_acceleration…) and what the program uses itself (print_source_values).
                    given = print_source_values(source_values, template_variables.get(src[0], set()))
                    if given:
                        entry['source_values'] = {'dialect': src[0], 'values': given,
                                                  'preset': name if name != kept_name else from_source[0]}
                        entry['source_values'] = {k: entry['source_values'][k]
                                                  for k in ('dialect', 'preset', 'values')}
                        w.stats['prints with source_values (%s)' % src[0]] += 1
                if kind == 'print':
                    print_configs[(b.id, rel)] = (name, c)
                if kind == 'filament' and (c.get('compatible_prints', '').strip() or
                                           c.get('compatible_prints_condition', '').strip()):
                    print_limited.append((b, rel, entry, c))
                w.write(rel, entry)
                vendor[group].append(rel)
                w.stats[kind] += 1
                by_name.setdefault((kind, b.id, name), (rel, entry['compatible']))
                by_name.setdefault((kind, None, name), (rel, entry['compatible']))
                by_name.setdefault((kind, b.id, kept_name), (rel, entry['compatible']))
                if split_nozzle or (kind == 'filament' and len(plan) > 1):
                    # Found by the kept name (the one a printer of the bundle names): the entry for that printer.
                    split_of[by_name[(kind, b.id, kept_name)][0]].append((rel, entry['compatible']))
                by_kind[kind].append((b.id, rel, entry['compatible']))
                if kind == 'filament':
                    material_of[rel] = entry['material']['type']
                    temperature_of[rel] = num((entry['profile']['settings'].get('machine', {}).get('variables', {})
                                               or {}).get('temperature'))

    # Filaments for some prints only (compatible_prints / compatible_prints_condition): the prints of the pack they fit,
    # as the source program decides it (a print named in the list, or else one whose values meet the condition).
    limited_to = {}  # filament entry path -> the print entry paths it is for
    for b, rel, entry, c in print_limited:
        fits = prints_for(c, print_configs)
        if fits is not None:
            entry['compatible_prints'] = fits
            limited_to[rel] = set(fits)
            w.write(rel, entry)
            w.stats['filaments for some prints only'] += 1

    # Defaults of each printer, as pack entries: the ones its source names, or else the first compatible one of its
    # own bundle, or of any bundle.
    members = {n: set(k) for k, n in compat_sets.items()}
    bundle_of = {rel: v['id'] for v in index['vendors'] for rel in v['printers']}

    def fits(compat, pid):
        return compat is None or pid in members[compat]

    def pick(kind, names, rel, also=lambda entry_path: True):
        """The default profiles of one kind for a printer, as pack entries, and how they were found.

        kind   'filament', 'print', 'sla_material' or 'sla_print'.
        names  the profile names the printer's source gives as its defaults (one per extruder for filaments).
        rel    the printer's entry path.
        also   one more condition a profile must meet besides fitting the printer (for a filament: fitting the
               printer's default print, when the filament is for some prints only).

        Returns ([entry path], how): 'source' (the named ones fit), 'compatible' (the first that fits, because the
        named one does not: the source programs do the same when a printer is selected), 'source, nothing fits'
        or 'none'."""
        pid, bid = printer_ids[rel], bundle_of[rel]
        out, unfit, unfit_hits = [], 0, []
        for n in names:
            n = n[:-len(' @Template')] if n.endswith(' @Template') else n
            hit = by_name.get((kind, bid, n)) or by_name.get((kind, None, n))
            if hit and hit[0] in split_of:  # a print split by nozzle: the one of the printer's nozzle
                hit = next((h for h in split_of[hit[0]] if fits(h[1], pid)), hit)
            if hit and hit[0] not in out:
                # Only one that fits the printer: the source programs take the first compatible profile when the
                # one a printer names does not fit it.
                if fits(hit[1], pid) and also(hit[0]):
                    out.append(hit[0])
                else:
                    unfit += 1
                    unfit_hits.append(hit[0])
        if unfit:
            w.stats['default %s named by the source but not compatible' % kind] += 1
        if out:
            return out, 'source'
        # The first compatible one of the printer's own bundle, then of a bundle of the same maker, then of any; for
        # a filament, of the same material as the one the source names (PLA for a PLA) before any other.
        brand = canonical_vendor(bid)
        wanted = {material_of.get(r) for r in unfit_hits} - {None, ''} if kind == 'filament' else set()
        for rank in (0, 1, 2):
            for same in ((True, False) if wanted else (False,)):
                for b2, r2, compat in by_kind[kind]:
                    level = 0 if b2 == bid else 1 if canonical_vendor(b2) == brand else 2
                    if level == rank and compat is not None and fits(compat, pid) and also(r2) and \
                            (not same or material_of.get(r2) in wanted):
                        return [r2], 'compatible'
        if unfit_hits:
            # Nothing in the pack fits: the one the source names, as the source program would still have it.
            return unfit_hits, 'source, nothing fits'
        return [], 'none'

    name_of_entry = {hit[0]: name for (kind, _, name), hit in by_name.items() if kind == 'filament'}
    # printer entry path -> the default materials its model's source lists (machine_model, "default_materials"), the
    # factory's own short list of filaments for the model.
    model_materials = {rel: m.get('default_materials', []) for v in index['vendors'] for m in v['models']
                       for rel in m.get('printers', [])}

    def named(kind, name, rel):
        """The pack entry (path, compatible set) that a profile name of a printer's source means, or None."""
        name = name[:-len(' @Template')] if name.endswith(' @Template') else name
        return by_name.get((kind, bundle_of[rel], name)) or by_name.get((kind, None, name))

    print_name = {rel: (name, num(c.get('layer_height'))) for (_, rel), (name, c) in print_configs.items()}

    def pick_print(wanted, rel, also=lambda entry_path: True):
        """The default print of a printer, as pack entries, and how it was found.

        wanted  the print name the printer's source gives ('' when it gives none).
        rel     the printer's entry path.
        also    one more condition the print must meet.

        The named one if it fits. If not, what is closest to it, by the two things that PrusaSlicer and OrcaSlicer
        compare (PresetBundle.cpp, PreferedPrintProfileMatch): the same name before " @" ("0.20mm Standard"), then
        the same layer height, then the first that fits; of the printer's own bundle before others. Without this a
        printer whose "0.20mm Standard" does not list it opened with the first print of the alphabet, at 0.08 mm."""
        out, how = pick('print', [wanted] if wanted else [], rel, also)
        if how != 'compatible' or not wanted:
            return out, how
        pid, bid = printer_ids[rel], bundle_of[rel]
        try:
            height = num(by_id[bid].flat('print', wanted, everything).get('layer_height')) if bid in by_id else None
        except KeyError:
            height = None
        if height is None:  # the named print is not in the bundle: the height its name begins with ("0.20mm ...")
            stated = re.match(r'(\d*\.\d+) ?mm', wanted)
            height = float(stated.group(1)) if stated else None
        alias = wanted.strip('*').split(' @')[0]
        best = None
        for order, (b2, r2, compat) in enumerate(by_kind['print']):
            if b2 != bid or compat is None or not fits(compat, pid) or not also(r2):
                continue
            name, own_height = print_name[r2]
            same_height = height is not None and own_height is not None and abs(own_height - height) < 0.0005
            score = (0 if name.split(' @')[0] == alias else 1 if same_height else 2, order)
            best = min(best, (score, r2)) if best else (score, r2)
        return ([best[1]] if best else out), how

    def pick_filaments(names, rel, also):
        """The default filament of each extruder of a printer, as pack entries, and how they were found.

        names  the filament names the printer's source gives, one per extruder.
        rel    the printer's entry path.
        also   one more condition a filament must meet (fitting the printer's default print).

        For each extruder, in this order: the named filament if it fits; the filament of the same name made for
        this printer (the format conversion splits "Flashforge Generic PLA" into one filament per printer, and
        leaves the plain name as a hidden base); the first one that fits of the same material as the named one
        (the source programs prefer the same filament type when the selected one does not fit); the first of the
        model's own default materials that fits (Creality Print's K2 Pro 0.8 names "Hyper PLA ", which no filament
        is called); the first one that fits. A named filament that does not list the printer is never forced onto
        it (owner, 2026-12-22: as the program does, which falls back to a compatible one). Without this an
        extruder got the first filament in alphabetical order, of any material (an ABS
        where the factory default is a PLA). Returns ([entry path, one per extruder that got one], how): 'source'
        when every extruder has the named filament, 'compatible' when some has another, 'source, nothing fits',
        'none'."""
        pid, bid = printer_ids[rel], bundle_of[rel]
        brand = canonical_vendor(bid)
        usable = []  # (rank, order, entry path): the filaments that fit, the printer's own bundle first
        for order, (b2, r2, compat) in enumerate(by_kind['filament']):
            if compat is not None and fits(compat, pid) and also(r2):
                usable.append((0 if b2 == bid else 1 if canonical_vendor(b2) == brand else 2, order, r2))
        usable.sort()
        # The model's materials are named as in the source program ("Generic PLA @System"); the format conversion
        # calls the shared ones "@Orca". Compared as one, or a model that lists only Generic PLA matched nothing.
        wanted_names = [library_name(n) for n in model_materials.get(rel, [])]
        listed = sorted((r for _, _, r in usable if library_name(name_of_entry.get(r, '')) in wanted_names),
                        key=lambda r: wanted_names.index(library_name(name_of_entry[r])))
        plain_pla = [r for _, _, r in usable if name_of_entry.get(r, '').split(' @')[0] == 'Generic PLA']
        any_pla = [r for _, _, r in usable if material_name(material_of.get(r)) == 'PLA']
        # When nothing else says which filament: never simply the first of the alphabet (that gave "AliZ PA-CF" at
        # 290 C, too hot for a hot end with a PTFE tube, to 22 printers).
        #  - OrcaSlicer family: a PLA of the model's own list; else its list; else Generic PLA (OrcaSlicer's own
        #    ORCA_DEFAULT_FILAMENT). Which one the program ends up on for these machines is not verified; the order
        #    is chosen for safety.
        #  - A PrusaSlicer bundle: its model's list (Voron: ABS first), also by the name before " @" (the list names
        #    the high-flow 0.4 nozzle's profiles, and the other nozzles have their own).
        listed_pla = [r for r in listed if material_name(material_of.get(r)) == 'PLA']
        if bundle_family(bid) == 'orcaslicer':
            last_resort = listed_pla or listed or plain_pla or any_pla
        else:
            aliases = [n.split(' @')[0] for n in wanted_names]
            by_alias = sorted((r for _, _, r in usable if name_of_entry.get(r, '').split(' @')[0] in aliases),
                              key=lambda r: aliases.index(name_of_entry[r].split(' @')[0]))
            last_resort = listed or by_alias or plain_pla or any_pla
        last_resort = last_resort or [r for _, _, r in usable]
        out, exact, unfit_hits = [], 0, []
        for name in names:
            hit = named('filament', name, rel)
            if hit and hit[0] in split_of:  # a filament separated by printer: the one for this printer
                hit = next((h for h in split_of[hit[0]] if fits(h[1], pid)), hit)
            if hit and fits(hit[1], pid) and also(hit[0]):
                out.append(hit[0])
                exact += 1
                continue
            if hit:
                unfit_hits.append(hit[0])
            # The plain name, without the asterisks of a hidden base and the " @<bundle>" the conversion adds.
            base = re.sub(r' @%s$' % re.escape(bid), '', name.strip('*'))
            same_name = [r for _, _, r in usable if name_of_entry.get(r, '') == base
                         or name_of_entry.get(r, '').startswith(base + ' @')]
            if not same_name:
                # The same product for another printer or nozzle: the name before " @" (the programs call it the
                # preset's alias, and prefer it when the selected filament does not fit: PrusaSlicer's
                # PreferedFilamentProfileMatch). The Prusa CORE One L 0.25 names "Prusament PLA @COREONE HF0.4",
                # which is for the high-flow 0.4 nozzle: it gets the Prusament PLA made for it, not the first PLA
                # of the alphabet.
                alias = base.split(' @')[0]
                same_name = [r for _, _, r in usable if name_of_entry.get(r, '').split(' @')[0] == alias]
            material = material_of.get(hit[0]) if hit else None
            if not material and bid in by_id and ('filament', name) in everything:
                # A hidden base ("*Flashforge Generic PLA @...*") is no pack entry, but its section says its type.
                try:
                    types = split_list(by_id[bid].flat('filament', name, everything).get('filament_type', ''))
                    material = types[0].strip('"') if types else None
                except KeyError:
                    material = None
            material = material or material_name(name)  # the type that the name itself says ("... Generic PLA @...")
            kind = material_name(material)  # "PLA Basic" is PLA, "PACF Pro" is PA-CF
            same_material = [r for _, _, r in usable
                             if material and (material_of.get(r) == material or
                                              (kind and material_name(material_of.get(r)) == kind))]
            choice = (same_name or same_material or listed or last_resort)[:1]
            wanted_temperature = temperature_of.get(hit[0]) if hit else None
            if choice and not same_name and wanted_temperature and material and \
                    (temperature_of.get(choice[0]) or 0) > wanted_temperature + HOTTER_THAN_FACTORY_C:
                # The first of the same type is much hotter than the factory's: the one of that type whose
                # temperature is closest to it (the iQ TiQ8: PACF Pro at 265 C, "AliZ PA-CF" is at 290 C and
                # Fiberlogy PA12+CF15 at 265 C).
                close = closest_in_temperature(material, wanted_temperature, [r for _, _, r in usable])
                choice = close[:1] or choice
            out += choice
        if unfit_hits:
            w.stats['default filament named by the source but not compatible'] += 1
        if out:
            return out, 'source' if exact == len(names) else 'compatible'
        if not names and usable:
            return last_resort[:1], 'compatible'
        if unfit_hits:
            return unfit_hits, 'source, nothing fits'
        return [], 'none'

    def closest_in_temperature(material, wanted, candidates):
        """The candidates of the type of `material`, the closest to `wanted` degrees C first.

        Nylons are one family (PA, PA6-CF, PAHT-CF...); a carbon-fibre one only by carbon-fibre ones. Candidates
        hotter than the factory's by more than HOTTER_THAN_FACTORY_C are left out."""
        def family(text):
            upper = (text or '').upper()
            return 'PA' if re.match(r'(PA|PAHT|PACF|PPA)(?![A-Z])|PA\d|PACF|PAHT', upper) else material_name(upper)

        def fibre(r):
            return 'CF' in ((name_of_entry.get(r) or '') + ' ' + (material_of.get(r) or '')).upper()

        wants_fibre = 'CF' in material.upper()
        found = [r for r in candidates if family(material_of.get(r)) == family(material) and
                 fibre(r) == wants_fibre and temperature_of.get(r) and
                 temperature_of[r] <= wanted + HOTTER_THAN_FACTORY_C]
        return sorted(found, key=lambda r: abs(temperature_of[r] - wanted))

    for rel, entry in printer_entries.items():
        d = entry.pop('defaults')
        if entry['technology'] == 'sla':
            resins, how_r = pick('sla_material', [d['resin']] if d['resin'] else [], rel)
            prints, how_p = pick('sla_print', [d['print']] if d['print'] else [], rel)
            entry['defaults'] = {'resin': resins[:1], 'resin_print': prints[:1]}
            w.stats['default resin: ' + how_r] += 1
        else:
            # The print first: a filament may be for some prints only (compatible_prints_condition: in PrusaSlicer's
            # own bundle, the CORE One with the high-temperature hotend names a default filament that is not for
            # its prints), and the program then selects the first filament that fits both the printer and the print.
            prints, how_p = pick_print(d['print'], rel)
            # When the print the printer names does not fit it, the closest print that fits AND that the printer's
            # default filament is for, so the factory filament stays: for the CORE One with the high-temperature
            # hotend PrusaSlicer has two prints, "High Temperature" (no PLA is for it) and "Regular" (263 filaments,
            # the default Prusament PLA among them).
            first_named = named('filament', d['filament'][0], rel) if d['filament'] else None
            if how_p != 'source' and prints and first_named and fits(first_named[1], printer_ids[rel]) and \
                    first_named[0] in limited_to and prints[0] not in limited_to[first_named[0]]:
                other, _ = pick_print(d['print'], rel, lambda r: r in limited_to[first_named[0]])
                if other:
                    prints, how_p = other, 'compatible, for the default filament'
            default_print = prints[0] if prints else None
            fils, how_f = pick_filaments(
                d['filament'], rel,
                lambda r: r not in limited_to or default_print is None or default_print in limited_to[r])
            entry['defaults'] = {'filament': fils, 'print': prints[:1]}
            w.stats['default filament: ' + how_f] += 1
        w.stats['default print: ' + how_p] += 1
        entry['source_defaults'] = d

    # The program's defaults (its PrintConfig.cpp) for the variables of its G-code that a preset does not set, as the
    # program fills them: in the printer's values, named in program_defaults.
    if program_defaults:
        machine_keys = collections.defaultdict(set)  # dialect -> keys that some machine preset of it sets
        for entry in printer_entries.values():
            g = entry.get('gcode') or {}
            if g.get('origin') == 'source_program':
                machine_keys[g['dialect']].update(g.get('values') or {})
        for rel, entry in printer_entries.items():
            g = entry.get('gcode') or {}
            d = g.get('dialect')
            if g.get('origin') != 'source_program' or d not in program_defaults:
                continue
            names = template_names(g.get('templates') or {}) | template_variables_filaments.get(d, set())
            values = g.setdefault('values', {})
            # Only machine options: a filament's value comes with the filament.
            added = sorted(n for n in names if n not in values and n in program_defaults[d] and n in machine_keys[d])
            for n in added:
                values[n] = program_defaults[d][n]
            if added:
                g['program_defaults'] = added
                w.stats['printers with program defaults in values (%s)' % d] += 1

    refs = build_models(w, index, printer_entries)

    # The compatible sets name printers by their place in index['printers']: move them to the model variants
    # (several source printers can end on the same variant when a model came from two sources).
    old = sorted(printer_ids, key=printer_ids.get)
    unique = []
    place = {}
    for rel in old:
        ref = refs[rel]
        if ref not in place:
            place[ref] = len(unique)
            unique.append(ref)
    remapped = {}
    for key, n in compat_sets.items():
        remapped[n] = sorted({place[refs[old[i]]] for i in key})
    index['printers'] = unique
    compat_out = [remapped[n] for n in range(len(compat_sets))]

    for v in index['vendors']:
        v['counts'] = {k: len(v[k]) for k in ('models', 'printers', 'filaments', 'prints', 'resins', 'resin_prints')}
    # The translation of each dialect's keys to the engine's (docs/FORMAT.md, «Traducción de claves»).
    index['translation'] = {}
    tables = {'prusaslicer': translation.table_json('prusaslicer', keys_seen)}
    for dialect in ('orcaslicer', 'crealityprint', 'elegooslicer', 'cura'):
        kinds = sorted({k for d, k in renames.samples if d == dialect})  # the same file each run
        if not kinds:
            continue
        seen = {k: set().union(*[set(x for x, v in sv.items() if not isinstance(v, dict))
                                  for sv, _ in renames.samples[(dialect, k)]]) for k in kinds}
        found = {k: renames.renames(dialect, k) for k in kinds}
        orca_family = dialect in ('orcaslicer', 'crealityprint', 'elegooslicer')
        tables[dialect] = translation.table_json(dialect, seen, found, fallback=converter_renames(
            args.tisma_converter) if orca_family else None, plates=converter_plates(
            args.tisma_converter) if orca_family else None, source={
            'how': 'the same presets in the source program and in Tisma Slicer\'s bundle: a key whose value the bundle '
                   'has under a PrusaSlicer name in nearly every preset', 'presets': {
                       translation.KIND_NAMES[k]: len(renames.samples[(dialect, k)]) for k in kinds}})
    for dialect, table in tables.items():
        rel = os.path.join('translation', dialect + '.json')
        w.write(rel, table)
        index['translation'][dialect] = rel
        for kind, rows in table['kinds'].items():
            for row in rows.values():
                w.stats['translation %s %s: %s' % (dialect, kind, row['group'])] += 1
    w.write('compatible.json', {'format': 'tisma-pack-compatible', 'version': FORMAT_VERSION, 'sets': compat_out})
    renamed_printers(index, w.stats)
    index['counts'] = dict(w.stats)
    w.write('index.json', index)
    w.write('stats.json', {'counts': dict(w.stats),
                           'left_out': w.left_out, 'source_over_bundle': w.over,
                           'official_over_replaced': official_differences(official, args.profiles, w.stats, by_path),
                           'unmapped_keys': {k: dict(v.most_common()) for k, v in w.unmapped.items()}})
    print(json.dumps(dict(w.stats)))


if __name__ == '__main__':
    main()
