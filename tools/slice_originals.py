#!/usr/bin/env python3
"""
slice_originals.py - slices a test cube with the ORIGINAL programs, printer by printer, and compares with the pack.

WHAT IT IS
    A check that does not trust any reading of the profile files, neither tools/convert.py's nor
    tools/check_gcode_sources.py's: it runs the original slicer itself (PrusaSlicer, OrcaSlicer) with each printer's
    own profile, takes the G-code file the program writes, and looks at three things in it:

      1. the start and end G-code TEMPLATE the program used, which it writes back in the settings block at the end
         of the file (after resolving the profile's inheritance its own way). It must be the pack's
         gcode.templates.start / end, byte for byte;
      2. the start and end G-code AS PRINTED (variables filled in, the lines the program adds around them). This is
         the expected result for the engine: what a slice of the same cube with the same profiles has to give;
      3. the pack's CONVERTED COPY of the start and end G-code (profile.settings.machine.start_gcode / end_gcode,
         the text with "simple variables" that the engine can print without its macro processor). Its lines must
         be found, in order and with nothing between them, in what the program printed; only where the copy still
         has a variable (a temperature that the filament fills in) may the printed line differ;
      4. what else the printer needs in the file: the container (text, or Prusa's binary G-code) and the pictures
         (thumbnails: format and size of each), e.g. what a Prusa MINI needs to show the model on its screen.

WHAT IT IS FOR
    Owner's request (2026-12-16): check that the text is the same machine by machine, slicing with the original
    programs to compare the resulting start and end G-code, and learn from the results how pictures are passed to
    printers such as the Prusa MINI.

HOW IT FITS WITH THE REST
    Runs after tools/fetch_sources.py (the checkouts and the folder of bundles) and tools/convert.py (the pack).
    The programs are not fetched by this tool; give it their executables (see USAGE). Its result is one JSON per
    vendor in <out>/reference/ and a summary in <out>/report.json. It exits 1 if a template the program used is
    not the pack's, or if a converted copy is not what the program printed.

    Which program slices which printer:
      - a printer of a PrusaSlicer bundle (gcode origin "bundle"): PrusaSlicer, with a settings folder that has only
        that vendor's bundle (and the filament templates) installed, selecting the profiles by name as a user does;
      - a printer of the OrcaSlicer family read from its program (origin "source_program", JSON presets): the
        OrcaSlicer executable run on the profile folder of the printer's own program at the pinned commit (the
        executable looks for profiles next to itself, so a copy of it is placed beside each folder). For a fork
        (Creality Print, Bambu Studio...) this is OrcaSlicer's engine reading the fork's profiles, not the fork's
        own program: a preset it cannot read is reported as "not sliced", never as a difference;
      - a printer read from Cura: not sliced. Cura fills the variables of the start G-code in its graphical
        program before calling its engine, and has no command line that does it.

CONVENTIONS
    - The test model is a 20 mm cube written by this tool (no file is downloaded).
    - The profiles used are the ones the printer's source names as its defaults; if the program refuses them, the
      pack's own defaults for the printer.
    - Lines the programs add for the time estimate (M73) are kept in the reference, but they depend on the model
      and are marked so a comparison can skip them.
    - Texts are compared as UTF-8 bytes; the settings block escapes line ends as the bundles do.

USAGE
    slice_originals.py <pack> <upstream.args> <bundles dir> <out dir>
                       [--prusa-slicer BIN] [--bgcode BIN] [--orca-slicer BIN --orca-share DIR]
                       [--program REPOSITORY=EXECUTABLE ...] [--only TEXT] [--jobs N]
    slice_originals.py <pack> <upstream.args> <bundles dir> <out dir> --check-reference reference/sliced

    --program gives a manufacturer's own slicer installed on the computer (Bambu Studio, Creality Print, QIDI
    Studio...) for the printers read from its repository, which OrcaSlicer's executable cannot load:
        --program https://github.com/bambulab/BambuStudio=/opt/BambuStudio/bin/bambu-studio --only BambuStudio_BBL

    The second form needs no slicer: it compares the pack's converted copies with the sections of a reference made
    by an earlier run (the one kept in reference/sliced), for the printers whose templates have not changed since.
    The CI runs it, so a change to the converter cannot break a converted copy without notice.

    python3 tools/slice_originals.py pack upstream.args upstream/bundles sliced \\
        --prusa-slicer /opt/prusa-slicer/bin/prusa-slicer --bgcode /opt/libbgcode/bin/bgcode \\
        --orca-slicer /opt/orca/bin/.orca-slicer-wrapped --orca-share /opt/orca/share/OrcaSlicer
"""

import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream  # only unescape_cstyle: how a text of a settings block is read back  # noqa: E402

# =====================================================================================================================
# ============================================== Configuration ========================================================
# =====================================================================================================================

# CUBE_SIDE_MM
#   Side of the test cube, in millimetres. 20 mm prints in every machine of the pack (the smallest bed is larger)
#   and slices in about a second. A larger model only makes the run slower: the start and end G-code do not depend
#   on it, except for a few printers whose start G-code uses the model's size, which is why it is fixed here.
CUBE_SIDE_MM = 20

# SLICE_TIMEOUT_S
#   Seconds one run of a program may take. PrusaSlicer needs about 25 s only to load Prusa's own bundle (7000
#   filaments); a slice that takes ten times that is stuck. Too low and big bundles are reported as "not sliced".
SLICE_TIMEOUT_S = 300

# The files of a PrusaSlicer settings folder that install a bundle: the bundle itself goes in vendor/, and the
# application's own file lists which printer models the user has switched on.
PRUSA_APP_CONFIG = 'PrusaSlicer.ini'

# Bundle of filament templates that PrusaSlicer installs next to every vendor (other vendors' printers use them).
PRUSA_TEMPLATES = 'Templates'

# The options of the settings block that hold the start and end G-code, by family of program.
TEMPLATE_KEYS = {'prusaslicer': {'start': 'start_gcode', 'end': 'end_gcode'},
                 'orcaslicer': {'start': 'machine_start_gcode', 'end': 'machine_end_gcode'}}

# Lines a program adds that depend on the sliced model and not on the printer: remaining time and progress.
MODEL_DEPENDENT = re.compile(r'M73 ')

# A variable left in the pack's converted copy: {name}, {name[0]} or the older [name]. In the printed G-code its
# place is taken by a value, so in a comparison it stands for "anything on this line".
SIMPLE_VARIABLE = re.compile(r'\{[a-z_][a-z0-9_]*(?:\[\d+\])?\}|\[[a-z_][a-z0-9_]*\]')


# =====================================================================================================================
# ================================================ The pack ===========================================================
# =====================================================================================================================

def pack_printers(pack):
    """Every FFF printer variant of the pack, with what is needed to slice it.

    pack  folder of the pack.

    Yields dicts: key ("<model file>#<variant>"), vendor (bundle id), name (the printer preset's name), gcode (the
    variant's G-code block over the model's common one), source_defaults and defaults (profile names)."""
    index = json.load(open(os.path.join(pack, 'index.json'), encoding='utf-8'))
    names = {}

    def name_of(path):
        if path not in names:
            entry = json.load(open(os.path.join(pack, path), encoding='utf-8'))
            names[path] = entry.get('profile', {}).get('name', '')
        return names[path]

    for vendor in index['vendors']:
        for model_ref in vendor['models']:
            model = json.load(open(os.path.join(pack, model_ref['file']), encoding='utf-8'))
            if model.get('technology') != 'fff':
                continue
            common = model.get('common', {}).get('gcode', {})
            for variant in model['variants']:
                own = variant.get('gcode', {})
                gcode = dict(common, **own)
                gcode['templates'] = dict(common.get('templates', {}), **own.get('templates', {}))
                gcode['from'] = dict(common.get('from') or {}, **(own.get('from') or {}))
                gcode['source'] = dict(common.get('source') or {}, **(own.get('source') or {}))
                defaults = variant.get('defaults', {})
                machine = dict(model.get('common', {}).get('settings', {}).get('machine', {}),
                               **variant.get('settings', {}).get('machine', {}))
                yield {'key': '%s#%s' % (model_ref['file'], variant['id']), 'vendor': vendor['id'],
                       'name': variant.get('name', ''), 'gcode': gcode,
                       'converted': {'start': machine.get('start_gcode'), 'end': machine.get('end_gcode')},
                       'source_defaults': variant.get('source_defaults', {}),
                       'defaults': {'print': [name_of(p) for p in defaults.get('print', [])],
                                    'filament': [name_of(p) for p in defaults.get('filament', [])]}}


# =====================================================================================================================
# ========================================= Reading a sliced file =====================================================
# =====================================================================================================================

def settings_block(lines, family):
    """{option: text} of the settings block a program writes in its G-code file.

    lines   the file's lines.
    family  'prusaslicer' ("; prusaslicer_config = begin" ... "end") or 'orcaslicer' ("; CONFIG_BLOCK_START" ...).

    A value is the text after " = ", as the program wrote it (line ends escaped)."""
    begin, end = (('; prusaslicer_config = begin', '; prusaslicer_config = end') if family == 'prusaslicer'
                  else ('; CONFIG_BLOCK_START', '; CONFIG_BLOCK_END'))
    out, inside = {}, False
    for line in lines:
        if line == begin:
            inside = True
        elif line == end:
            inside = False
        elif inside and line.startswith('; ') and ' = ' in line:
            key, _, value = line[2:].partition(' = ')
            out[key] = value
        elif inside and line.startswith('; ') and line.endswith(' ='):
            out[line[2:-2]] = ''
    return out


def custom_sections(lines):
    """(start lines, end lines) of a sliced file: the custom G-code before the first layer and after the last.

    Both PrusaSlicer and OrcaSlicer write ";TYPE:Custom" where custom G-code begins and ";LAYER_CHANGE" at each
    layer. The start section runs from the first ";TYPE:Custom" to the first ";LAYER_CHANGE": the printer's start
    G-code, the filament's, and the lines the program adds between them (units, positioning, extrusion mode). The
    end section runs from the last ";TYPE:Custom" to the end of the commands (the comments with the totals, or
    OrcaSlicer's "; EXECUTABLE_BLOCK_END"). Returns ([], []) parts when a marker is missing."""
    customs = [i for i, line in enumerate(lines) if line == ';TYPE:Custom']
    layers = [i for i, line in enumerate(lines) if line == ';LAYER_CHANGE']
    start = lines[customs[0] + 1:layers[0]] if customs and layers and customs[0] < layers[0] else []
    end = []
    if customs and layers and customs[-1] > layers[-1]:
        for line in lines[customs[-1] + 1:]:
            if line.startswith(('; filament used', '; EXECUTABLE_BLOCK_END', '; prusaslicer_config', '; objects_info')):
                break
            end.append(line)
        while end and not end[-1].strip():
            end.pop()
    return start, end


def thumbnails_in(lines):
    """The pictures embedded in a sliced file: [{"format", "width", "height", "bytes"}], in file order.

    They are comment blocks: "; thumbnail begin 16x16 500" (PNG), "; thumbnail_QOI begin ...", "; thumbnail_JPG
    begin ..."; the number is the length of the base64 text that follows."""
    out = []
    for line in lines:
        m = re.match(r'; thumbnail(_[A-Z]+)? begin (\d+)x(\d+) (\d+)', line)
        if m:
            out.append({'format': (m.group(1) or '_PNG')[1:], 'width': int(m.group(2)), 'height': int(m.group(3)),
                        'bytes': int(m.group(4))})
    return out


def read_sliced(path, family, bgcode):
    """Everything this tool takes from one sliced file.

    path    the file the program wrote.
    family  'prusaslicer' or 'orcaslicer'.
    bgcode  Prusa's converter executable, for a binary file; None if not available.

    Returns {"container", "settings", "start", "end", "thumbnails"}; raises ValueError if the file is binary and
    cannot be converted."""
    with open(path, 'rb') as f:
        binary = f.read(4) == b'GCDE'
    if binary:
        if not bgcode:
            raise ValueError('binary G-code and no converter given')
        packed = os.path.splitext(path)[0] + '.bgcode'
        os.replace(path, packed)
        subprocess.run([bgcode, packed], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(path, encoding='utf-8', errors='surrogateescape', newline='') as f:
        lines = [line.rstrip('\r') for line in f.read().split('\n')]
    start, end = custom_sections(lines)
    return {'container': 'binary G-code (.bgcode)' if binary else 'text',
            'settings': settings_block(lines, family), 'start': start, 'end': end, 'thumbnails': thumbnails_in(lines)}


# =====================================================================================================================
# =============================================== PrusaSlicer =========================================================
# =====================================================================================================================

def prusa_models(bundle_path):
    """{printer model id: [variant names]} of a PrusaSlicer bundle ([printer_model:ID] sections, "variants")."""
    models, model = collections.OrderedDict(), None
    with open(bundle_path, encoding='utf-8', newline='') as f:
        for line in f.read().split('\n'):
            line = line.strip(' \t\r')
            m = re.match(r'\[printer_model:(.+)\]$', line)
            if m:
                model = m.group(1)
            elif line.startswith('['):
                model = None
            elif model and re.match(r'variants\s*=', line):
                models[model] = [v.strip() for v in line.partition('=')[2].split(';') if v.strip()]
    return models


# Settings folders already made in this run, and the lock that guards making one: several printers of a vendor are
# sliced at the same time, and a folder rewritten while another PrusaSlicer reads it gives that one half a bundle
# (it then slices with its built-in defaults, or fails with "'=' character not found").
_DATADIRS = {}
_DATADIRS_LOCK = threading.Lock()


def prusa_datadir(vendor, bundles, work):
    """A PrusaSlicer settings folder with one vendor installed, every printer model switched on.

    vendor   bundle name (the .ini without extension).
    bundles  folder of the official bundles.
    work     where the folder is made.

    Installing only the vendor in use keeps a run short: the program reads every installed bundle at each start.
    The folder is made once per run. Returns the folder."""
    with _DATADIRS_LOCK:
        if vendor not in _DATADIRS:
            _DATADIRS[vendor] = _make_prusa_datadir(vendor, bundles, work)
        return _DATADIRS[vendor]


def _make_prusa_datadir(vendor, bundles, work):
    """Writes the settings folder of prusa_datadir (same arguments and result); call it through prusa_datadir."""
    folder = os.path.join(work, 'prusa', vendor)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(os.path.join(folder, 'vendor'), exist_ok=True)
    config = []
    for name in dict.fromkeys([vendor, PRUSA_TEMPLATES]):
        source = os.path.join(bundles, name + '.ini')
        if not os.path.isfile(source):
            continue
        shutil.copyfile(source, os.path.join(folder, 'vendor', name + '.ini'))
        models = prusa_models(source)
        if models:
            config += ['[vendor:%s]' % name] + ['model:%s = %s' % (m, ';'.join(v)) for m, v in models.items()] + ['']
    with open(os.path.join(folder, PRUSA_APP_CONFIG), 'w', encoding='utf-8') as f:
        f.write('\n'.join(config) + '\n')
    return folder


def slice_prusa(printer, tools, bundles, work, cube):
    """Slices the cube for one printer with PrusaSlicer. Returns (sliced file or None, profiles used, messages)."""
    datadir = prusa_datadir(printer['vendor'], bundles, work)
    out = os.path.join(work, 'out', re.sub(r'[^A-Za-z0-9._-]+', '_', printer['key']) + '.gcode')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    source = printer['source_defaults']
    choices = [(source.get('print', ''), [f for f in source.get('filament', []) if f]),
               ((printer['defaults']['print'] or [''])[0], printer['defaults']['filament'])]
    messages = []
    for print_name, filaments in dict.fromkeys((p, tuple(f)) for p, f in choices if p and f):
        if os.path.exists(out):
            os.remove(out)
        command = [tools['prusa_slicer'], '--datadir', datadir, '--export-gcode',
                   '--printer-profile', printer['name'], '--print-profile', print_name]
        for filament in filaments:
            command += ['--material-profile', filament]
        command += ['--output', out, cube]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=SLICE_TIMEOUT_S,
                                 cwd=os.path.join(work, 'out'))  # a program's own log files stay there
        except subprocess.TimeoutExpired:
            messages.append('timed out with %s / %s' % (print_name, ', '.join(filaments)))
            continue
        if os.path.isfile(out) and os.path.getsize(out):
            return out, {'print': print_name, 'filament': list(filaments)}, messages
        said = [line for line in (run.stdout + run.stderr).splitlines()
                if line.strip() and 'inherits an unknown preset' not in line]
        messages.append('%s / %s: %s' % (print_name, ', '.join(filaments), ' | '.join(said[-3:])[:400]))
    return None, {}, messages


# =====================================================================================================================
# ============================================= OrcaSlicer family =====================================================
# =====================================================================================================================

class OrcaProfiles:
    """The profile folder of one program of the OrcaSlicer family, and an OrcaSlicer executable placed to read it.

    OrcaSlicer looks for its system profiles in ../share/OrcaSlicer/profiles from its executable, so the
    executable is copied into <work>/orca/<n>/bin and the share folder is rebuilt with links, its "profiles" being
    the program's own folder at the pinned commit."""

    def __init__(self, profiles, tools, work, number, installed=None):
        """profiles   the program's resources/profiles folder at the pinned commit.
        tools      the executables given on the command line.
        work       the work folder.
        number     a number that names this program's folder inside it.
        installed  the program's own executable, installed on this computer (--program): it is then run where it
                   is, with its own resources, and only the presets to slice are given to it from `profiles`. The
                   parents of a preset ("inherits") are then the installed version's, which may not be the pinned
                   commit's: the comparison of templates shows it if they differ."""
        self.profiles = profiles
        self.indexes = {}
        self.installed = bool(installed)
        if installed:
            self.executable = installed
            return
        root = os.path.join(work, 'orca', str(number))
        share = os.path.join(root, 'share', 'OrcaSlicer')
        if os.path.isdir(root):
            shutil.rmtree(root)
        os.makedirs(os.path.join(root, 'bin'))
        os.makedirs(share)
        self.executable = os.path.join(root, 'bin', 'orca-slicer')
        shutil.copyfile(tools['orca_slicer'], self.executable)
        os.chmod(self.executable, 0o755)
        for entry in os.listdir(tools['orca_share']):
            if entry != 'profiles':
                os.symlink(os.path.join(tools['orca_share'], entry), os.path.join(share, entry))
        os.symlink(profiles, os.path.join(share, 'profiles'))

    def file_of(self, vendor, kind, name):
        """Path of the preset `name` of a vendor (kind: 'machine', 'process' or 'filament'), by the vendor's index;
        a filament also from the shared filament library. None if no index names it."""
        for folder in (vendor, 'OrcaFilamentLibrary') if kind == 'filament' else (vendor,):
            if folder not in self.indexes:
                path = os.path.join(self.profiles, folder + '.json')
                self.indexes[folder] = json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else {}
            for entry in self.indexes[folder].get(kind + '_list', []):
                if entry.get('name') == name:
                    return os.path.join(self.profiles, folder, entry['sub_path'])
        return None

    def defaults_of(self, vendor, machine, depth=0):
        """(default print name, [default filament names]) that a machine preset names in the original files.

        vendor, machine  the vendor folder and the preset's name.

        A preset that does not set them takes its parent's ("inherits"), as the program does. The names are the
        original program's; the pack's own names can differ (the format conversion renames some profiles)."""
        path = self.file_of(vendor, 'machine', machine)
        if not path or not os.path.isfile(path) or depth > 20:
            return '', []
        preset = json.load(open(path, encoding='utf-8'))
        print_name = preset.get('default_print_profile', '')
        filaments = preset.get('default_filament_profile', [])
        filaments = [filaments] if isinstance(filaments, str) else list(filaments)
        if (not print_name or not filaments) and preset.get('inherits'):
            parent_print, parent_filaments = self.defaults_of(vendor, preset['inherits'], depth + 1)
            print_name, filaments = print_name or parent_print, filaments or parent_filaments
        return print_name, [f for f in filaments if f]


def slice_orca(printer, program, work, cube):
    """Slices the cube for one printer with the OrcaSlicer executable on its program's profiles.

    Returns (sliced file or None, profiles used, messages)."""
    gcode = printer['gcode']
    where = next((v for v in gcode['from'].values() if isinstance(v, str) and '/' in v), '')
    vendor = where.split('/')[0]
    machine = program.file_of(vendor, 'machine', gcode['source'].get('preset', ''))
    if not machine:
        return None, {}, ['machine preset %r not in the index of %s' % (gcode['source'].get('preset'), vendor)]
    source = printer['source_defaults']
    choices = [program.defaults_of(vendor, gcode['source'].get('preset', '')),
               (source.get('print', ''), [f for f in source.get('filament', []) if f]),
               ((printer['defaults']['print'] or [''])[0], printer['defaults']['filament'])]
    messages = []
    for print_name, filaments in dict.fromkeys((p, tuple(f)) for p, f in choices if p and f):
        process = program.file_of(vendor, 'process', print_name)
        filament_files = [program.file_of(vendor, 'filament', f) for f in filaments]
        if not process or not all(filament_files):
            messages.append('%s / %s: not in the index of %s' % (print_name, ', '.join(filaments), vendor))
            continue
        out = os.path.join(work, 'out', re.sub(r'[^A-Za-z0-9._-]+', '_', printer['key']))
        if os.path.isdir(out):
            shutil.rmtree(out)
        os.makedirs(out)
        command = [program.executable, '--debug', '1', '--slice', '0', '--load-settings', machine + ';' + process,
                   '--load-filaments', ';'.join(filament_files), '--outputdir', out, cube]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=SLICE_TIMEOUT_S,
                                 cwd=os.path.join(work, 'out'))  # a program's own log files stay there
        except subprocess.TimeoutExpired:
            messages.append('timed out with %s' % print_name)
            continue
        sliced = os.path.join(out, 'plate_1.gcode')
        if os.path.isfile(sliced) and os.path.getsize(sliced):
            return sliced, {'print': print_name, 'filament': list(filaments)}, messages
        said = [line for line in (run.stdout + run.stderr).splitlines() if line.strip()]
        messages.append('%s / %s: %s' % (print_name, ', '.join(filaments), ' | '.join(said[-3:])[:400]))
    return None, {}, messages


# =====================================================================================================================
# ================================================ Comparing ==========================================================
# =====================================================================================================================

def compare_templates(sliced, printer, family):
    """Compares the templates the program used with the pack's.

    Returns {"start": verdict, "end": verdict}: 'equal', or a dict with both texts when they differ. The program
    writes the text with its line ends escaped; it is read back as the program reads a bundle."""
    out = {}
    for which, key in TEMPLATE_KEYS[family].items():
        used = upstream.unescape_cstyle(sliced['settings'].get(key, ''))
        ours = printer['gcode']['templates'].get(which, '')
        # The settings block is written from the text the program holds, whose trailing spaces a bundle line
        # cannot carry either way: one newline at the very end is all that is set aside.
        if used.encode('utf-8', 'surrogateescape') == ours.encode('utf-8', 'surrogateescape'):
            out[which] = 'equal'
        elif used.rstrip('\n') == ours.rstrip('\n'):
            out[which] = 'equal but for the last line end'
        else:
            out[which] = {'program': used, 'pack': ours}
    return out


def printed_lines(lines, without_comments):
    """The lines of a text that a comparison of printed G-code looks at.

    lines             G-code lines.
    without_comments  True for a binary file: PrusaSlicer drops the comment at the end of a command line when it
                      packs the G-code (a line that is only a comment stays), so both sides are compared without it.

    Blank lines and the model-dependent lines (M73) are left out; trailing spaces do not count."""
    out = []
    for line in lines:
        if without_comments and not line.lstrip().startswith(';'):
            line = line.split(';')[0]
        line = line.rstrip()
        if line and not MODEL_DEPENDENT.match(line):
            out.append(line)
    return out


def compare_converted(section, converted, binary):
    """Looks for the pack's converted copy inside what the program printed.

    section    the printed start (or end) section, as lines.
    converted  the pack's converted copy (a text), or None when the pack has none for this printer.
    binary     whether the sliced file was binary G-code (see printed_lines).

    Returns 'no converted copy', 'equal' (every line of the copy is printed, in order and contiguous, a variable
    standing for anything), or a dict that shows the first line that does not fit at the best position found."""
    if not converted:
        return 'no converted copy'
    printed = printed_lines(section, binary)
    wanted = printed_lines(converted.split('\n'), binary)
    if not wanted:
        return 'equal'
    patterns = []
    for line in wanted:
        parts = SIMPLE_VARIABLE.split(line)
        patterns.append(re.compile('.*?'.join(re.escape(p) for p in parts)) if len(parts) > 1 else line)

    def fits(pattern, line):
        return pattern == line if isinstance(pattern, str) else bool(pattern.fullmatch(line))

    best = (-1, 0)  # (lines matched, position)
    for position in range(max(len(printed) - len(wanted) + 1, 1)):
        matched = 0
        while matched < len(wanted) and position + matched < len(printed) and \
                fits(patterns[matched], printed[position + matched]):
            matched += 1
        if matched == len(wanted):
            return 'equal'
        best = max(best, (matched, -position))
    matched, position = best[0], -best[1]
    return {'lines_matched': matched, 'of': len(wanted), 'pack': wanted[matched],
            'program': printed[position + matched] if position + matched < len(printed) else '(end of the section)'}


def template_hashes(printer):
    """SHA-256 of the pack's start and end templates (UTF-8 bytes), as {"start": hex, "end": hex}.

    Kept in the reference so a later check can tell whether the pack still has the template that was sliced."""
    return {which: hashlib.sha256(printer['gcode']['templates'].get(which, '').encode('utf-8', 'surrogateescape'))
            .hexdigest() for which in ('start', 'end')}


def check_reference(printers, reference):
    """Compares the pack with a reference made earlier, without slicing anything.

    printers   the pack's printers (pack_printers).
    reference  folder of the reference (<vendor>.json files).

    For each printer whose templates are still the ones that were sliced, the converted copy must be found in the
    sections the program printed then. Returns (counts, [lines about converted copies that do not fit]). A printer
    that is new, was not sliced, or whose template changed since only counts: its reference is out of date and
    has to be made again with the programs."""
    counts, wrong, loaded = collections.Counter(), [], {}
    for printer in printers:
        if printer['vendor'] not in loaded:
            path = os.path.join(reference, printer['vendor'] + '.json')
            loaded[printer['vendor']] = (json.load(open(path, encoding='utf-8'))['printers']
                                         if os.path.isfile(path) else {})
        entry = loaded[printer['vendor']].get(printer['key'])
        if not entry or entry.get('status') != 'sliced':
            counts['no sliced reference'] += 1
            continue
        hashes = template_hashes(printer)
        for which in ('start', 'end'):
            if entry.get('pack_templates_sha256', {}).get(which) != hashes[which]:
                counts['%s: reference out of date (the template changed)' % which] += 1
                continue
            verdict = compare_converted(entry[which], printer['converted'][which], entry['container'] != 'text')
            counts['%s converted copy: %s' % (which, verdict if isinstance(verdict, str) else 'DIFFERENT')] += 1
            if not isinstance(verdict, str):
                wrong.append('%s %s: pack %r, program %r' % (printer['key'], which, verdict['pack'][:90],
                                                             verdict['program'][:90]))
    return counts, wrong


def work_on(printer, tools, programs, bundles, work, cube):
    """Slices one printer and returns its entry of the reference (see the file header)."""
    gcode = printer['gcode']
    entry = {'printer': printer['name'], 'vendor': printer['vendor']}
    if gcode['source'].get('decision'):
        entry['decision'] = gcode['source']['decision']  # the pack's template is not the printer's own, on purpose
    if gcode.get('origin') == 'bundle' and tools.get('prusa_slicer') and \
            os.path.isfile(os.path.join(bundles, printer['vendor'] + '.ini')):
        family = 'prusaslicer'
        path, used, messages = slice_prusa(printer, tools, bundles, work, cube)
        entry['program'] = 'PrusaSlicer'
    elif gcode.get('origin') == 'source_program' and gcode.get('dialect') != 'cura' and \
            gcode['source'].get('repository') in programs:
        family = 'orcaslicer'
        path, used, messages = slice_orca(printer, programs[gcode['source']['repository']], work, cube)
        program = programs[gcode['source']['repository']]
        entry['program'] = ('%s, installed on the computer' % os.path.basename(program.executable)
                            if program.installed
                            else 'OrcaSlicer executable on the profiles of %s' % gcode['source']['repository'])
    else:
        entry['status'] = 'no program to slice it here (%s, %s)' % (gcode.get('origin'), gcode.get('dialect'))
        return entry
    entry['messages'] = messages
    if not path:
        entry['status'] = 'not sliced'
        return entry
    try:
        sliced = read_sliced(path, family, tools.get('bgcode'))
    except (ValueError, subprocess.CalledProcessError) as error:
        entry['status'] = 'not read: %s' % error
        return entry
    finally:
        for leftover in (path, os.path.splitext(path)[0] + '.bgcode'):
            if os.path.isfile(leftover):
                os.remove(leftover)  # 2500 sliced files would fill the disk; the sections are kept in the reference
    entry.update({'status': 'sliced', 'profiles': used, 'container': sliced['container'],
                  'thumbnails': sliced['thumbnails'],
                  'thumbnails_setting': sliced['settings'].get('thumbnails', ''),
                  'templates': compare_templates(sliced, printer, family),
                  'pack_templates_sha256': template_hashes(printer),
                  'converted_copy': {which: compare_converted(sliced[which], printer['converted'][which],
                                                              sliced['container'] != 'text')
                                     for which in ('start', 'end')},
                  'start': sliced['start'], 'end': sliced['end']})
    return entry


# =====================================================================================================================
# ================================================== Main =============================================================
# =====================================================================================================================

def write_cube(path):
    """Writes the test cube as a text STL file: 12 triangles, CUBE_SIDE_MM on a side, standing on Z 0."""
    s = CUBE_SIDE_MM
    corners = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    with open(path, 'w', encoding='ascii') as f:
        f.write('solid cube\n')
        for face in faces:
            f.write(' facet normal 0 0 0\n  outer loop\n')
            for corner in face:
                f.write('   vertex %d %d %d\n' % corners[corner])
            f.write('  endloop\n endfacet\n')
        f.write('endsolid cube\n')


def main():
    """Slices every printer and writes the reference and the report (see the file header for the usage)."""
    ap = argparse.ArgumentParser()
    ap.add_argument('pack')
    ap.add_argument('upstream_args', help='the arguments tools/fetch_sources.py printed (--upstream=REPOSITORY=DIR)')
    ap.add_argument('bundles', help='the folder of bundles tools/fetch_sources.py built')
    ap.add_argument('out')
    ap.add_argument('--prusa-slicer', help='PrusaSlicer executable')
    ap.add_argument('--bgcode', help="Prusa's binary G-code converter (libbgcode's bgcode)")
    ap.add_argument('--orca-slicer', help='OrcaSlicer executable itself (not a wrapper script)')
    ap.add_argument('--orca-share', help="OrcaSlicer's resources folder (share/OrcaSlicer)")
    ap.add_argument('--program', action='append', default=[], metavar='REPOSITORY=EXECUTABLE',
                    help="a program of the OrcaSlicer family installed on this computer, for the printers read from "
                         "that repository (e.g. https://github.com/bambulab/BambuStudio=C:/.../bambu-studio.exe). It "
                         "must take OrcaSlicer's command line (--slice, --load-settings, --load-filaments, "
                         "--outputdir), as Bambu Studio and its forks do")
    ap.add_argument('--check-reference', metavar='DIR',
                    help='slice nothing: compare the pack with the reference in DIR, made by an earlier run')
    ap.add_argument('--only', default='', help='only the printers whose key or vendor contains this text')
    ap.add_argument('--jobs', type=int, default=os.cpu_count() or 1, help='programs run at the same time')
    args = ap.parse_args()

    if args.check_reference:
        counts, wrong = check_reference(pack_printers(args.pack), args.check_reference)
        print(json.dumps(dict(sorted(counts.items())), ensure_ascii=False))
        print('%d converted copies are not what the program printed' % len(wrong))
        for line in sorted(wrong)[:40]:
            print('  ' + line)
        sys.exit(1 if wrong else 0)

    work = os.path.join(os.path.abspath(args.out), 'work')
    os.makedirs(work, exist_ok=True)
    cube = os.path.join(work, 'cube.stl')
    write_cube(cube)
    tools = {'prusa_slicer': args.prusa_slicer, 'bgcode': args.bgcode, 'orca_slicer': args.orca_slicer,
             'orca_share': args.orca_share}
    programs = {}
    installed = dict(spec.split('=', 1) for spec in args.program)
    for number, spec in enumerate(open(args.upstream_args, encoding='utf-8').read().split()):
        if spec.startswith('--upstream='):
            repository, _, folder = spec[len('--upstream='):].rpartition('=')
            profiles = os.path.join(folder, 'resources', 'profiles')
            if not os.path.isdir(profiles) or not any(n.endswith('.json') for n in os.listdir(profiles)):
                continue
            if repository in installed:  # the program itself, over OrcaSlicer's executable on its profiles
                programs[repository] = OrcaProfiles(profiles, tools, work, number, installed[repository])
            elif args.orca_slicer and args.orca_share:
                programs[repository] = OrcaProfiles(profiles, tools, work, number)

    printers = [p for p in pack_printers(args.pack) if args.only in p['key'] or args.only in p['vendor']]
    by_vendor = collections.defaultdict(dict)
    counts = collections.Counter()
    different = []  # templates the program used that are not the pack's
    copies = []  # converted copies that are not what the program printed
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = {pool.submit(work_on, p, tools, programs, os.path.abspath(args.bundles), work, cube): p
                for p in printers}
        for done, job in enumerate(concurrent.futures.as_completed(jobs), 1):
            printer, entry = jobs[job], job.result()
            by_vendor[printer['vendor']][printer['key']] = entry
            counts[entry['status'].split(' (')[0]] += 1
            for which, verdict in entry.get('templates', {}).items():
                if not isinstance(verdict, str) and entry.get('decision'):
                    verdict = 'different by a recorded decision'
                counts['%s template: %s' % (which, verdict if isinstance(verdict, str) else 'DIFFERENT')] += 1
                if not isinstance(verdict, str):
                    different.append('%s %s' % (printer['key'], which))
            for which, verdict in entry.get('converted_copy', {}).items():
                counts['%s converted copy: %s' % (which, verdict if isinstance(verdict, str) else 'DIFFERENT')] += 1
                if not isinstance(verdict, str):
                    copies.append('%s %s: pack %r, program %r' % (printer['key'], which, verdict['pack'][:90],
                                                                  verdict['program'][:90]))
            if done % 100 == 0:
                print('%d of %d' % (done, len(printers)), file=sys.stderr, flush=True)

    reference = os.path.join(args.out, 'reference')
    os.makedirs(reference, exist_ok=True)
    for vendor, entries in by_vendor.items():
        with open(os.path.join(reference, vendor + '.json'), 'w', encoding='utf-8', newline='\n') as f:
            json.dump({'model': '%d mm cube' % CUBE_SIDE_MM, 'printers': dict(sorted(entries.items()))}, f,
                      ensure_ascii=False, indent=1)
            f.write('\n')
    report = {'printers': len(printers), 'counts': dict(sorted(counts.items())), 'different': sorted(different),
              'converted_copy_different': sorted(copies),
              'not_sliced': sorted('%s: %s' % (k, '; '.join(e.get('messages', []))[:300])
                                   for entries in by_vendor.values() for k, e in entries.items()
                                   if e['status'] == 'not sliced')}
    with open(os.path.join(args.out, 'report.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print(json.dumps(report['counts'], ensure_ascii=False))
    print('%d templates differ from the pack' % len(different))
    for line in different[:40]:
        print('  ' + line)
    print('%d converted copies are not what the program printed' % len(copies))
    for line in sorted(copies)[:40]:
        print('  ' + line)
    sys.exit(1 if different or copies else 0)


if __name__ == '__main__':
    main()
