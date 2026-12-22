#!/usr/bin/env python3
"""
fetch_sources.py - fetches the original programs and builds the converter's input from them.

WHAT IT IS
    The first step of a pack build. It reads sources.json, checks out every original program at the commit written
    there, and makes the folder of bundles that tools/convert.py reads.

WHAT IT IS FOR
    Owner's rule (2026-12-16): the pack is made from the original slicers' profiles, for every model and brand, and
    not from the copies that Tisma Slicer keeps in its resources/profiles. So no bundle of that folder is read
    (except the ones Tisma Slicer wrote itself and no original program has: sources.json, "own_bundles"). What
    this tool makes instead:

        <dir>/bundles/<Vendor>.ini        PrusaSlicer's official vendor bundles, each file copied byte for byte from
        <dir>/bundles/<Vendor>/...        Prusa's profile repositories, in the version that the PrusaSlicer version
                                          of sources.json installs; with the vendor's pictures and bed models
        <dir>/bundles/Orca_*.ini          OrcaSlicer's vendors          \
        <dir>/bundles/CrealityPrint_*.ini Creality Print's vendors       | converted here, from the checkouts, with
        <dir>/bundles/ElegooSlicer_*.ini  Elegoo Slicer's vendors        | Tisma Slicer's conversion tools
        <dir>/bundles/Cura_*.ini          UltiMaker Cura's definitions   | (tools/profiles of its checkout)
        <dir>/bundles/Belt_*.ini          the belt printers             /
        <dir>/official/<prefix>*.ini      the manufacturers' own slicers (Bambu Studio, QIDI Studio...), converted
                                          the same way; convert.py puts them in place of OrcaSlicer's models
        <dir>/bundles.json                where each bundle came from (repository, commit, file, version)

HOW IT FITS WITH THE REST
    .github/workflows/check.yml and release.yml run it, then tools/convert.py <dir>/bundles ... $(cat upstream.args),
    then tools/check_gcode_sources.py, which reads the same checkouts again on its own and compares every G-code of
    the pack with them, byte for byte.

    Tisma Slicer's tools only change the FORMAT of a profile (OrcaSlicer's JSON or Cura's definitions into a
    PrusaSlicer-format bundle); the start and end G-code and the values of their variables are afterwards taken by
    convert.py from the original files themselves. The same tools, run on the same commits, give the bundles that
    Tisma Slicer has in its repository: 113 of its 179 converted bundles come out identical byte for byte (all of
    Cura's and the belt printers'), and the other 66 differ only in one option the tool has learnt since
    (xy_hole_compensation) and in pictures and bed models it now finds.

CONVENTIONS
    - A checkout holds only the folders named in sources.json ("directory"), at exactly its "commit".
    - A bundle of Prusa's repositories is copied with shutil.copyfile: not one byte changes (some have Windows line
      ends; convert.py reads them as PrusaSlicer does).
    - Standard output is one line of arguments for tools/convert.py; everything for people goes to standard error.

USAGE
    fetch_sources.py <sources.json> <dir> [<Tisma Slicer's tools/profiles/convert_orca_profiles.py>]

    python3 tools/fetch_sources.py sources.json upstream source/tools/profiles/convert_orca_profiles.py > upstream.args
    python3 tools/convert.py upstream/bundles pack ... $(cat upstream.args)

    Without the third argument only the "converted_from" programs are fetched and no bundle is made (enough for the
    tools that only read the original files).
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys

# =====================================================================================================================
# ============================================== Configuration ========================================================
# =====================================================================================================================

# The dialect of each OrcaSlicer-family program, as tools/upstream.py names it. A program listed here gets a
# --source-config argument: its own PrintConfig.cpp, for the defaults of the options its G-code uses.
# A repository that is not here (Cura, VertexSlice) has no such file and gets none.
DIALECTS = {'https://github.com/SoftFever/OrcaSlicer': 'orcaslicer',
            'https://github.com/CrealityOfficial/CrealityPrint': 'crealityprint',
            'https://github.com/ELEGOO-3D/ElegooSlicer': 'elegooslicer'}

# Name of the folder, inside <dir>, that becomes the input of tools/convert.py.
BUNDLES_FOLDER = 'bundles'

# Files of a vendor folder in Prusa's repositories that are NOT pictures or bed models of the vendor: every
# version of the bundle (2.5.19.ini ...) and the list of versions (index.idx). Everything else in the folder is
# copied next to the bundle, where the bundle's "thumbnail", "bed_model" and "bed_texture" lines look for it.
NOT_AN_ASSET = ('.ini', '.idx')

# The order in which the families are converted. It matters: each of Tisma Slicer's tools leaves out the printer
# models that the folder already has (a model of PrusaSlicer's bundles is not converted again from OrcaSlicer, and
# one of OrcaSlicer's is not converted again from Cura), so a different order gives different bundles. This is
# the order that reproduces Tisma Slicer's own bundles from the same commits.
CONVERSION_ORDER = ('OrcaSlicer', 'Creality Print', 'Elegoo Slicer', 'UltiMaker Cura')


def say(text):
    """Prints a line for the person reading the build log (standard error: standard output is for arguments)."""
    print(text, file=sys.stderr)


# =====================================================================================================================
# ================================================== Git ==============================================================
# =====================================================================================================================

def git(*args, cwd=None):
    """Runs git with these arguments in folder cwd. Raises subprocess.CalledProcessError if git fails."""
    subprocess.run(['git'] + list(args), cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def fetch(s, root, cone=True):
    """A checkout of s["repository"] at s["commit"] holding only s["directory"].

    s     an entry of sources.json: "repository" (URL), "commit" (full hash, or a tag reference) and optionally
          "directory" (the paths to check out: a space-separated text or a list; without it, the whole repository).
    root  folder that receives the checkout, in a subfolder named after the repository.
    cone  True: the paths are folders (git's fast "cone" mode). False: they may also be single files.

    Returns the checkout's folder. Fetching only that commit, without history and without the files outside the
    paths, keeps a build to a few hundred megabytes instead of several gigabytes."""
    folder = os.path.join(root, s['repository'].rstrip('/').split('/')[-1])
    if not os.path.isdir(os.path.join(folder, '.git')):
        os.makedirs(folder, exist_ok=True)
        git('init', '-q', cwd=folder)
        git('remote', 'add', 'origin', s['repository'] + '.git', cwd=folder)
    if s.get('directory'):
        paths = s['directory'].split() if isinstance(s['directory'], str) else s['directory']
        if not cone:
            # Anchored at the root: "/resources/profiles/BBL.json" is that file, "/resources/profiles/BBL/" the folder.
            paths = ['/' + p.strip('/') + ('' if os.path.splitext(p)[1] else '/') for p in paths]
        git('sparse-checkout', 'set', *([] if cone else ['--no-cone']), *paths, cwd=folder)
    git('fetch', '-q', '--depth', '1', '--filter=blob:none', 'origin', s['commit'], cwd=folder)
    git('checkout', '-q', 'FETCH_HEAD', cwd=folder)
    return folder


# =====================================================================================================================
# ====================================== PrusaSlicer's official vendor bundles ========================================
# =====================================================================================================================
#
# Prusa publishes every vendor bundle of PrusaSlicer in four repositories (Prusa's own printers and the other
# makers', filament and resin). A vendor is a folder with one file per version of its bundle and an index.idx that
# says which PrusaSlicer versions each bundle version is for:
#
#     min_slic3r_version = 2.9.6
#     2.5.19 Optimized start gcode ...
#     2.5.18 Added ...
#     min_slic3r_version = 2.9.4-rc0
#     2.4.16 Added ...
#
# PrusaSlicer installs the highest bundle version whose range holds the running program version. This section does
# the same for the version of sources.json, so the pack carries what a user of that PrusaSlicer has today.

def semantic_version(text):
    """A semantic version as something that compares in the right order.

    text  e.g. "2.9.4-rc0", "2.5.19", "1.0.0-alpha0+build".

    Returns ((major, minor, patch), is_release, prerelease text): a release sorts after its own pre-releases
    ("2.9.4-rc0" < "2.9.4"), as semantic versioning says. Build metadata (after "+") does not count."""
    core, _, prerelease = text.strip().split('+')[0].partition('-')
    numbers = tuple(int(n) for n in core.split('.'))
    return (numbers + (0, 0, 0))[:3], prerelease == '', prerelease


def index_versions(index_path):
    """The versions that an index.idx lists.

    Returns [(bundle version text, minimum program version, maximum program version)], in the file's order; the
    limits are semantic_version() results, None for "no limit". As in PrusaSlicer (Slic3r::GUI::Config::Index::load),
    a min_slic3r_version or max_slic3r_version line holds for every version line after it until another one
    replaces it; that is why an old block, lower in the file, carries both limits."""
    versions, minimum, maximum = [], None, None
    with open(index_path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            limit = re.match(r'(min|max)_slic3r_version\s*=\s*"?([^"\s]+)"?', line)
            if limit:
                if limit.group(1) == 'min':
                    minimum = semantic_version(limit.group(2))
                else:
                    maximum = semantic_version(limit.group(2))
                continue
            version = re.match(r'(\d+\.\d+\.\d+[^\s=]*)(\s|$)', line)
            if version:
                versions.append((version.group(1), minimum, maximum))
    return versions


def recommended_version(index_path, program_version):
    """The bundle version that PrusaSlicer `program_version` installs from this index.idx, or None if it has none.

    Mirrors Index::recommended and Version::is_slic3r_supported: the program version must be inside the range, a
    released program takes only released bundles (no "-alpha", "-beta" or "-rc" in the bundle version), and among
    those the highest bundle version wins."""
    program = semantic_version(program_version)
    best = None
    for text, minimum, maximum in index_versions(index_path):
        if (minimum and program < minimum) or (maximum and program > maximum):
            continue
        version = semantic_version(text)
        if not version[1] and program[1]:
            continue  # a pre-release bundle, and the program is a release
        if best is None or version > best[0]:
            best = (version, text)
    return best and best[1]


def copy_official_bundles(entry, checkout, bundles, program_version, record):
    """Copies every vendor of one of Prusa's profile repositories into the converter's input folder.

    entry            the repository's entry of sources.json ("repository", "commit").
    checkout         its checkout.
    bundles          the input folder being built; receives <Vendor>.ini and the folder <Vendor>/ with the vendor's
                     pictures and bed models.
    program_version  the PrusaSlicer version whose bundles are wanted, e.g. "2.9.8".
    record           dict filled with {vendor: {"repository", "commit", "file", "config_version"}}.

    The bundle is copied byte for byte. A vendor with no version for that program is left out and reported.
    Returns the number of vendors copied."""
    copied = 0
    for vendor in sorted(os.listdir(checkout)):
        folder = os.path.join(checkout, vendor)
        index_path = os.path.join(folder, 'index.idx')
        if not os.path.isfile(index_path):
            continue  # .git, README...
        version = recommended_version(index_path, program_version)
        source = version and os.path.join(folder, version + '.ini')
        if not source or not os.path.isfile(source):
            say('  %s: no bundle for PrusaSlicer %s, left out' % (vendor, program_version))
            continue
        if vendor in record:
            sys.exit('error: vendor %s is in two of the profile repositories' % vendor)
        shutil.copyfile(source, os.path.join(bundles, vendor + '.ini'))
        assets = [f for f in sorted(os.listdir(folder)) if not f.endswith(NOT_AN_ASSET)
                  and os.path.isfile(os.path.join(folder, f))]
        if assets:
            os.makedirs(os.path.join(bundles, vendor), exist_ok=True)
            for name in assets:
                shutil.copyfile(os.path.join(folder, name), os.path.join(bundles, vendor, name))
        record[vendor] = {'repository': entry['repository'], 'commit': entry['commit'],
                          'file': '%s/%s.ini' % (vendor, version), 'config_version': version}
        copied += 1
    return copied


def copy_own_bundles(names, tisma_profiles, bundles):
    """Copies the bundles that Tisma Slicer wrote itself (no original program has them) into the input folder.

    names           bundle names without ".ini" (sources.json, tisma_slicer.own_bundles).
    tisma_profiles  Tisma Slicer's resources/profiles.
    bundles         the input folder being built.

    Stops with an error if one is missing or if an original program already gave a bundle of that name: an own
    bundle must never shadow an original."""
    for name in names:
        source = os.path.join(tisma_profiles, name + '.ini')
        target = os.path.join(bundles, name + '.ini')
        if not os.path.isfile(source):
            sys.exit('error: own bundle %s is not in %s' % (name, tisma_profiles))
        if os.path.exists(target):
            sys.exit('error: own bundle %s would replace an original bundle of that name' % name)
        shutil.copyfile(source, target)
        if os.path.isdir(os.path.join(tisma_profiles, name)):
            shutil.copytree(os.path.join(tisma_profiles, name), os.path.join(bundles, name))


# =====================================================================================================================
# ================================ Bundles converted with Tisma Slicer's tools ========================================
# =====================================================================================================================

def run_tool(tool, arguments):
    """Runs one of Tisma Slicer's conversion tools and stops the build if it fails.

    tool       path of the script.
    arguments  its arguments.

    Its own report (hundreds of lines about presets it could not convert) is not shown: convert.py and
    check_gcode_sources.py judge the result against the original files."""
    subprocess.run([sys.executable, tool] + arguments, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def convert_families(data, checkouts, belt_checkout, bundles, tools_dir, tisma_root):
    """Converts the profiles of every program of sources.json "converted_from" into bundles of the input folder.

    data           sources.json.
    checkouts      {program name: checkout folder} of "converted_from".
    belt_checkout  checkout of "belt_printers" (BlackBelt Cura), or None.
    bundles        the input folder being built; it already holds PrusaSlicer's official bundles, which is what
                   makes the tools leave out the models PrusaSlicer has.
    tools_dir      Tisma Slicer's tools/profiles.
    tisma_root     Tisma Slicer's checkout (the tools read its option definitions, src/libslic3r).

    Returns {prefix: number of bundles made}."""
    by_program = {s['program']: s for s in data['converted_from']}
    for program in CONVERSION_ORDER:
        s = by_program.get(program)
        if not s or not s.get('tool'):
            continue
        tool = os.path.join(tools_dir, s['tool'])
        if s['tool'] == 'convert_cura_profiles.py':
            run_tool(tool, [os.path.join(checkouts[program], 'resources'), bundles, '--commit', s['commit']])
        else:
            run_tool(tool, [os.path.join(checkouts[program], 'resources', 'profiles'), bundles,
                            '--tisma-root', tisma_root, '--orca-commit', s['commit'], '--prefix', s['prefix'],
                            '--source', s['program'], '--url', s['repository']])
    belt = data.get('belt_printers')
    if belt and belt_checkout:
        run_tool(os.path.join(tools_dir, belt['tool']),
                 [belt_checkout, checkouts['VertexSlice'], checkouts['Creality Print'], bundles,
                  '--blackbelt-commit', belt['commit'],
                  '--vertexslice-commit', by_program['VertexSlice']['commit'],
                  '--creality-print-commit', by_program['Creality Print']['commit']])
    prefixes = [s['prefix'] for s in data['converted_from'] if s.get('prefix')] + ([belt['prefix']] if belt else [])
    return {p: len(glob.glob(os.path.join(bundles, p + '*.ini'))) for p in prefixes}


def convert_official(s, root, converter, tisma_root):
    """Converts the vendors of a manufacturer's own slicer (sources.json, "official") into <root>/official.

    s           the entry: "vendors", "prefix", "program", "repository", "commit", optionally "maker".
    root        the fetch folder.
    converter   Tisma Slicer's convert_orca_profiles.py.
    tisma_root  Tisma Slicer's checkout.

    Returns (checkout folder, [bundle paths]). These bundles are kept apart from the input folder: convert.py puts
    each in place of the same models of the bundles it "replaces" (a manufacturer's own slicer over OrcaSlicer)."""
    folder = fetch(s, os.path.join(root, 'official_sources'), cone=False)  # apart from converted_from's checkouts
    bundles = os.path.join(os.path.abspath(root), 'official')
    os.makedirs(bundles, exist_ok=True)
    subprocess.run([sys.executable, converter, os.path.join(folder, 'resources', 'profiles'), bundles,
                    '--tisma-root', tisma_root, '--orca-commit', s['commit'],
                    '--vendors', ','.join(s['vendors']), '--prefix', s['prefix'], '--source', s['program'],
                    '--url', s['repository']] + (['--maker', s['maker']] if s.get('maker') else []),
                   check=True, stdout=subprocess.DEVNULL)
    return folder, sorted(glob.glob(os.path.join(bundles, s['prefix'] + '*.ini')))


# =====================================================================================================================
# ================================================== Main =============================================================
# =====================================================================================================================

def main():
    """Fetches everything and prints the arguments for tools/convert.py (see the file header for the usage)."""
    sources, root = sys.argv[1], sys.argv[2]
    converter = sys.argv[3] if len(sys.argv) > 3 else None
    data = json.load(open(sources, encoding='utf-8'))
    out = []

    # --- the programs whose profiles are converted ---
    checkouts = {}
    for s in data['converted_from']:
        folder = fetch(s, root)
        checkouts[s['program']] = os.path.abspath(folder)
        out.append('--upstream=%s=%s' % (s['repository'], os.path.abspath(folder)))
        config = os.path.join(folder, 'src', 'libslic3r', 'PrintConfig.cpp')
        dialect = DIALECTS.get(s['repository'].rstrip('/'))
        if dialect and os.path.exists(config):
            # The program's option defaults, for the variables of its G-code that a preset does not set.
            out.append('--source-config=%s=%s' % (dialect, os.path.abspath(config)))
        say('%s at %s' % (s['program'], s['commit']))

    if converter:
        tools_dir = os.path.dirname(os.path.abspath(converter))
        tisma_root = os.path.abspath(os.path.join(tools_dir, '..', '..'))
        bundles = os.path.join(os.path.abspath(root), BUNDLES_FOLDER)
        if os.path.isdir(bundles):
            shutil.rmtree(bundles)  # never a bundle left from another build
        os.makedirs(bundles)
        record = {'bundles_folder': bundles, 'prusaslicer': {}, 'tisma_slicer': [], 'converted': {}}

        # --- PrusaSlicer itself (how it reads a bundle) and its official vendor bundles ---
        prusa = data['prusaslicer']
        prusa_checkout = fetch(prusa, os.path.join(root, 'prusaslicer'))
        record['program'] = {'program': prusa['program'], 'version': prusa['version'],
                             'repository': prusa['repository'], 'commit': prusa['commit'],
                             'checkout': os.path.abspath(prusa_checkout)}
        for entry in prusa['profiles']:
            checkout = fetch(entry, os.path.join(root, 'prusaslicer'))
            count = copy_official_bundles(entry, checkout, bundles, prusa['version'], record['prusaslicer'])
            say('%s at %s: %d vendors, as PrusaSlicer %s installs them'
                % (entry['repository'].rsplit('/', 1)[-1], entry['commit'], count, prusa['version']))

        # --- the bundles Tisma Slicer wrote itself ---
        own = data['tisma_slicer'].get('own_bundles', [])
        copy_own_bundles(own, os.path.join(tisma_root, data['tisma_slicer']['directory']), bundles)
        record['tisma_slicer'] = own
        if own:
            say('Tisma Slicer\'s own bundles (no original program has them): %s' % ', '.join(own))

        # --- the converted families ---
        belt = data.get('belt_printers')
        belt_checkout = fetch(belt, os.path.join(root, 'belt')) if belt else None
        record['converted'] = convert_families(data, checkouts, belt_checkout and os.path.abspath(belt_checkout),
                                               bundles, tools_dir, tisma_root)
        say('converted from the checkouts: %s'
            % ', '.join('%s %d' % (p, n) for p, n in sorted(record['converted'].items())))

        # --- Cura's materials (the preferred material of its machine definitions) ---
        materials = data.get('cura_materials')
        if materials:
            folder = fetch(materials, os.path.join(root, 'cura_materials'))
            out.append('--cura-materials=%s=%s' % (materials['repository'], os.path.abspath(folder)))
            say('%s at %s' % (materials['program'], materials['commit']))

        # --- the manufacturers' own slicers ---
        for s in data.get('official', []):
            folder, made = convert_official(s, root, converter, tisma_root)
            if not any(c['repository'] == s['repository'] for c in data['converted_from']):  # else read from there
                out.append('--upstream=%s=%s' % (s['repository'], os.path.abspath(folder)))
            replaces = s['replaces'] if isinstance(s['replaces'], list) else [s['replaces']]
            for ini in made:
                out.append('--official-bundle=%s=%s' % (ini, ','.join(replaces)))
            say('%s at %s (official, in place of %s)' % (s['program'], s['commit'], ', '.join(replaces)))

        origins = os.path.join(os.path.abspath(root), 'bundles.json')
        with open(origins, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(record, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write('\n')
        out.append('--bundle-origins=%s' % origins)
    print(' '.join(out))


if __name__ == '__main__':
    main()
