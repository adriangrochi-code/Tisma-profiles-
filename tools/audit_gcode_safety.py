#!/usr/bin/env python3
"""
=======================================================================================================================
 audit_gcode_safety.py -- safety audit of every FFF printer's start and end G-code in a converted pack
=======================================================================================================================

 What it is
   A report, not a gate. tools/check_gcode_sources.py proves that each template is the text of its source; this
   tool looks at what that text does to the machine: does the start G-code home and heat before it extrudes, does the
   end G-code turn the heaters off, does a literal move leave the bed, does a Prusa model check get a firmware code.
   What it lists is, today, what the source programs do as well (each finding was checked against them, see
   HANDOFF.md, "G-code safety audit"); a new kind of finding after a change of the converter or of a
   source is the thing to look at.

 How it fits
   Runs on the pack that tools/convert.py writes, after check_pack.py and check_gcode_sources.py (CI: check.yml, as
   a report that does not fail). It reads only the pack.

 Conventions
   - Templates are read as text: both branches of a macro {if}/{else} are read, placeholders are not evaluated, so a
     coordinate written with a variable ({print_bed_max[1]*0.8}) is not judged.
   - Lengths in mm, as in the pack (machine.bed corners, machine.max_height).
   - What each source program adds around the start G-code when the template sets no nozzle temperature (read in
     their GCode.cpp / CuraEngine's GCodeExport.cpp):
       PrusaSlicer, OrcaSlicer, Elegoo Slicer, Anycubic Slicer Next, Orca-Flashforge, Snapmaker Orca:
         M190 (bed, wait) and M104 (nozzle, no wait) before, M109 (nozzle, wait) after;
       Creality Print: M140 (bed, no wait) and M109 (nozzle, wait) before;
       Cura: M190 and M109 (wait) before, unless the template uses a temperature setting ({material_print_
         temperature...}); after the end G-code CuraEngine turns every nozzle off, and the bed off before it.

 Usage
   python3 tools/audit_gcode_safety.py <pack dir> [<report.json>]
   Prints the count of each finding; the report lists every variant with the line found.

 Findings
   start_no_home       the start G-code neither homes (G28) nor calls a firmware macro or procedure
   start_cold_extrude  the start G-code extrudes (net E > 1 mm) before any nozzle wait, counting what the source
                       program adds around it (above)
   start_no_heat       the start G-code sets no nozzle temperature and automatic temperatures are off
   end_no_heater_off   the end G-code turns no hotend off (M104/M109 S0) nor calls a macro or firmware procedure
                       (not judged for Cura, whose engine turns them off itself)
   end_no_bed_off      the same for the bed (M140/M190 S0)
   out_of_bed          a literal X/Y move in absolute mode more than BED_MARGIN_MM outside the bed (purge, park and
                       wipe areas of many machines are outside it on purpose)
   over_height         a literal Z move in absolute mode above the machine's max height
   model_code          a Prusa model check (M862.3) that takes [printer_model] while the pack's value for it is not
                       a firmware code (a name with spaces, such as "Prusa MINI", makes the printer refuse the file)
=======================================================================================================================
"""

import collections
import glob
import json
import os
import re
import sys

# =====================================================================================================================
# Configuration
# =====================================================================================================================

# BED_MARGIN_MM
#   How far outside the bed's bounding box (mm) a literal X/Y move may go before it is listed.
#   Range: 0..20. Default 10: purge lines and parking spots of many machines sit a few mm outside the printable area
#   (Prusa MINI Y-2, Bambu Lab A1 X-28.5 is listed); 0 lists every one of them, 20 hides real overruns.
BED_MARGIN_MM = 10.0

# EXTRUDE_BEFORE_WAIT_MM
#   Net filament (mm) a start G-code may push before a nozzle wait without being listed: small un-retractions are
#   normal. Range 0..5, default 1.
EXTRUDE_BEFORE_WAIT_MM = 1.0

# Firmware procedures that do the end of a print themselves: RepRapFirmware M0/M1 run stop.g/sleep.g, BQ's M801.
FIRMWARE_END_CODES = ('M0', 'M1', 'M801')

# Cura's temperature settings: one of them in the start G-code turns off Cura's prepended heat-and-wait
# (Cura's StartSliceJob, material_print_temp_prepend).
CURA_TEMPERATURE_SETTING = re.compile(
    r'\{(material_print_temperature|material_print_temperature_layer_0|default_material_print_temperature'
    r'|material_initial_print_temperature|material_final_print_temperature|material_standby_temperature'
    r'|print_temperature)(,\s?\w+)?\}')

# --- G-code text ---
COMMAND = re.compile(r'^\s*([GMT])(\d+)(?:\.\d+)?\b(.*)$', re.I)       # "G1 X10", "M862.3 P ...", "T0"
NUMBER_WORD = re.compile(r'([XYZEFS])\s*(-?\d+(?:\.\d+)?)(?![\w\[{])', re.I)  # a parameter with a literal number
MACRO_CONTROL = re.compile(r'\{\s*(?:if\b[^{}]*|elsif\b[^{}]*|else|endif)\s*\}')  # {if ...}, {else}, {endif}


# =====================================================================================================================
# Reading the pack
# =====================================================================================================================

def merged_gcode(model, variant):
    """The G-code block of a variant: the model's common block with the variant's own keys over it."""
    common, own = model['common'].get('gcode') or {}, variant.get('gcode') or {}
    block = dict(common, **own)
    for key in ('templates', 'values', 'source'):
        block[key] = dict(common.get(key) or {}, **(own.get(key) or {}))
    return block


def merged_settings(model, variant):
    """The settings of a variant: the model's common settings with the variant's own over them, group by group."""
    out = json.loads(json.dumps(model['common'].get('settings') or {}))
    for group, items in (variant.get('settings') or {}).items():
        if isinstance(items, dict):
            out.setdefault(group, {}).update(items)
        else:
            out[group] = items
    return out


# =====================================================================================================================
# Reading a template
# =====================================================================================================================

def command_lines(text):
    """The command lines of a template, without comments and with the macro control tags taken out, so that both
    branches of a condition are read."""
    for raw in (text or '').split('\n'):
        for part in MACRO_CONTROL.sub('\n', raw.split(';', 1)[0]).split('\n'):
            part = part.strip()
            if part:
                yield part


def is_macro_call(line):
    """True for a firmware macro (Klipper PRINT_START, Anycubic G9111 is a G code and is not one; RepRapFirmware
    M98): a line that is not a G/M/T command nor a template expression."""
    if line[0] in '{[':
        return False
    if re.match(r'^M98\b', line, re.I):
        return True
    return not COMMAND.match(line)


def scan(text, relative_extrusion):
    """Walks a template and returns what it does: {fact: [lines]} and the literal absolute moves (abs_X/Y/Z as
    (value, line)). relative_extrusion is the E mode before the template (the block's relative_extrusion)."""
    facts = collections.defaultdict(list)
    absolute_xyz, relative_e = True, relative_extrusion
    last_e, net_e, waited = 0.0, 0.0, False
    for line in command_lines(text):
        if is_macro_call(line):
            facts['macro'].append(line)
            waited = True  # a macro may heat and wait: not judged here
            continue
        match = COMMAND.match(line)
        if not match:
            continue  # a template expression on its own line ({...}, [...]): its output is not known here
        code = '%s%d' % (match.group(1).upper(), int(match.group(2)))
        rest = match.group(3)
        words = {k.upper(): float(v) for k, v in NUMBER_WORD.findall(rest)}
        if code == 'G90':
            absolute_xyz = True
        elif code == 'G91':
            absolute_xyz = False
        elif code in ('M82', 'M83'):
            relative_e = code == 'M83'
        elif code == 'G92' and 'E' in words:
            last_e = words['E']
        elif code in ('G28', 'G32', 'G161', 'G162', 'G9111'):
            # G28 everywhere; RepRapFirmware G32 (probe, homing first), MakerBot-style G161/G162, Anycubic G9111
            # (heat, home and level in one).
            facts['home'].append(line)
        elif code in ('M104', 'M109') or (code == 'G10' and 'S' in rest.upper()):
            facts['nozzle_temperature'].append(line)
            if code in ('M104', 'M109') and words.get('S', 1) == 0:
                facts['nozzle_off'].append(line)
            if code == 'M109':
                waited = True
        elif code == 'M116':
            waited = True
        elif code in FIRMWARE_END_CODES:
            facts['firmware_procedure'].append(line)
        elif code in ('M800',):
            facts['firmware_procedure'].append(line)  # BQ's start procedure (homes)
            facts['home'].append(line)
        elif code in ('M140', 'M190') and words.get('S', 1) == 0:
            facts['bed_off'].append(line)
        elif code == 'M862' and line.upper().startswith('M862.3'):
            facts['model_check'].append(line)
        if code in ('G0', 'G1', 'G2', 'G3'):
            if 'E' in words:
                relative = relative_e or not absolute_xyz
                net_e += words['E'] if relative else words['E'] - last_e
                if not relative:
                    last_e = words['E']
                if net_e > EXTRUDE_BEFORE_WAIT_MM and not waited:
                    facts['cold_extrude'].append(line)
            if absolute_xyz:
                for axis in 'XYZ':
                    if axis in words:
                        facts['abs_' + axis].append((words[axis], line))
    return facts


# =====================================================================================================================
# The audit
# =====================================================================================================================

def audit_variant(where, dialect, block, settings, found):
    """Adds the findings of one variant to found ({finding: [text]})."""
    templates = block['templates']
    machine = settings.get('machine', {})
    automatic = (settings.get('gcode') or {}).get('auto_temperatures', True)
    relative = bool(block.get('relative_extrusion') if block.get('relative_extrusion') is not None
                    else machine.get('relative_extrusion'))
    start, end = scan(templates.get('start'), relative), scan(templates.get('end'), relative)

    # --- start ---
    if not start['home'] and not start['macro']:
        found['start_no_home'].append(where)
    if not start['nozzle_temperature'] and not automatic and not start['macro']:
        found['start_no_heat'].append(where)
    if start['cold_extrude']:
        waits_before = (dialect == 'crealityprint' and not start['nozzle_temperature']) or \
            (dialect == 'cura' and not CURA_TEMPERATURE_SETTING.search(templates.get('start') or ''))
        if not waits_before:
            found['start_cold_extrude'].append('%s: %s' % (where, start['cold_extrude'][0]))

    # --- end (Cura turns the nozzles and the bed off itself) ---
    handled = end['macro'] or end['firmware_procedure'] or dialect == 'cura'
    if not end['nozzle_off'] and not handled:
        found['end_no_heater_off'].append(where)
    if not end['bed_off'] and not handled:
        found['end_no_bed_off'].append(where)

    # --- moves ---
    bed = machine.get('bed') or []
    if bed:
        xs, ys = [p[0] for p in bed], [p[1] for p in bed]
        for name, facts in (('start', start), ('end', end)):
            for axis, low, high in (('X', min(xs), max(xs)), ('Y', min(ys), max(ys))):
                outside = [(v, line) for v, line in facts['abs_' + axis]
                           if v < low - BED_MARGIN_MM or v > high + BED_MARGIN_MM]
                if outside:
                    found['out_of_bed'].append('%s %s: %s (bed %s %g..%g)' % (where, name, outside[0][1], axis,
                                                                           low, high))
    height = machine.get('max_height')
    for name, facts in (('start', start), ('end', end)):
        over = [line for v, line in facts['abs_Z'] if height and v > height + 0.01]
        if over:
            found['over_height'].append('%s %s: %s (max height %g)' % (where, name, over[0], height))

    # --- Prusa model check: the value the printer compares with its own code ---
    model_code = str(block['values'].get('printer_model', ''))
    for line in start['model_check']:
        if 'printer_model' in line and (not model_code or ' ' in model_code):
            found['model_code'].append('%s: %s (printer_model %r)' % (where, line, model_code))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pack = sys.argv[1]
    found, total = collections.defaultdict(list), 0
    for path in sorted(glob.glob(os.path.join(pack, 'vendors', '*', 'models', '*.json'))):
        with open(path, encoding='utf-8') as f:
            model = json.load(f)
        if model.get('technology') != 'fff':
            continue
        for variant in model['variants']:
            total += 1
            block = merged_gcode(model, variant)
            where = '%s#%s' % (os.path.relpath(path, os.path.join(pack, 'vendors')), variant['id'])
            audit_variant(where, block.get('dialect'), block, merged_settings(model, variant), found)
    report = {'fff_variants': total, 'counts': {k: len(v) for k, v in sorted(found.items())},
              'found': dict(sorted(found.items()))}
    if len(sys.argv) > 2:
        with open(sys.argv[2], 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=1, ensure_ascii=False)
    print(json.dumps({'fff_variants': total, **report['counts']}))


if __name__ == '__main__':
    main()
