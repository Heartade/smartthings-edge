#!/usr/bin/env python3
"""Capture experimental AC encoders from IRext per-remote AC binaries.

Builds IRext's C decoder (https://github.com/irext/core, MIT) with
tools/ac_catalog/irext_capture.c, captures every common state for the remotes
listed in irext_sources.json, reduces them to the same decision graphs as
generate.py, and merges them into manifest.json as experimental models.

Usage (from generic-ir-remote/):
  python tools/ac_catalog/generate_irext.py --core /path/to/irext-core \
      --binaries /path/to/irext-binaries_20260929 --work /scratch [--cc gcc]
--core is a checkout of irext/core at the pinned commit; --binaries is the
extracted binaries archive from irext/database. Use --update-hashes once after
reviewing a source change.
"""
import argparse, hashlib, json, os, shutil, subprocess
from pathlib import Path
import numpy as np
import generate as g

SOURCES = Path(__file__).with_name('irext_sources.json')
DIMS = [5, 23, 4, 2, 2, 2, 2, 1, 1]
DECODER = ['ir_decode.c', 'ir_utils.c', 'ir_tv_control.c', 'ir_ac_apply.c', 'ir_ac_build_frame.c',
           'ir_ac_parse_parameter.c', 'ir_ac_parse_forbidden_info.c', 'ir_ac_parse_frame_info.c',
           'ir_ac_binary_parse.c', 'ir_ac_control.c']

def core_digest(core):
    src = core / 'decoder' / 'src'
    digest = hashlib.sha256()
    for path in sorted([*src.glob('*.c'), *src.glob('include/*.h')], key=lambda p: p.relative_to(core).as_posix()):
        # Normalize CRLF so checkouts made with core.autocrlf=true hash the same.
        digest.update(path.relative_to(core).as_posix().encode() + b'\0' + path.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return digest.hexdigest()

def build(core, work, cc):
    src = core / 'decoder' / 'src'
    exe = work / ('irext_capture.exe' if os.name == 'nt' else 'irext_capture')
    subprocess.run([cc, '-O1', '-w', '-DBOARD_PC', '-I' + str(src / 'include'),
                    *[str(src / n) for n in DECODER], str(Path(__file__).with_name('irext_capture.c')),
                    '-o', str(exe)], check=True)
    return exe

def load(path):
    data = path.read_bytes()
    count = int.from_bytes(data[:4], 'little'); pos = 4; rows = []; maxlen = 0
    for _ in range(count):
        head = np.frombuffer(data, '<u4', 6, pos); pos += 24
        durations = np.frombuffer(data, '<u4', int(head[1]), pos); pos += 4 * int(head[1])
        rows.append((head, durations)); maxlen = max(maxlen, int(head[1]))
    assert pos == len(data) and count == int(np.prod(DIMS)), (pos, len(data), count)
    matrix = np.zeros((count, maxlen + 6), dtype=np.uint32)
    for i, (head, durations) in enumerate(rows):
        matrix[i, :6] = head; matrix[i, 6:6 + len(durations)] = durations
    return matrix

IREXT_MODE = [2, 0, 1, 4, 3]  # catalog auto,cool,heat,dry,fan -> IRext mode index

def describe(matrix, remote, info):
    """Advertise what IRext allows, and prove each advertised value changes the frame.

    irext_capture.c already normalizes requests per mode (clamped setpoint,
    nearest allowed fan) and reports the normalized values, so the model-wide
    range/fan list is the primary mode's capability plus other modes' fans.
    """
    lengths = matrix[:, 1].reshape(DIMS)
    if not np.all(lengths[:, :, :, 0] > 0):
        raise RuntimeError('IRext %d: missing power-off frames' % remote)
    frames = matrix.reshape(tuple(DIMS) + (matrix.shape[1],))
    caps = [info['modes'][IREXT_MODE[m]] for m in range(5)]
    modes = [m for m in range(5) if info['mode_mask'] >> IREXT_MODE[m] & 1 and lengths[m, :, :, 1].min() > 0]
    if not modes:
        raise RuntimeError('IRext %d: no usable mode' % remote)
    ranged = [m for m in modes if caps[m]['temp_min'] >= 0]
    primary = 1 if 1 in ranged else (ranged[0] if ranged else modes[0])
    lo, hi = (caps[primary]['temp_min'], caps[primary]['temp_max']) if caps[primary]['temp_min'] >= 0 else (16, 30)
    fan_bits = 0
    for m in modes: fan_bits |= caps[m]['speed_mask']
    fans = [f for f in range(4) if fan_bits >> f & 1] or [0]
    def frame(m, t, f):  # power on, swing off, previous power on
        return frames[m, t - 10, f, 1, 0, 0, 1, 0, 0].tobytes()
    for m in modes:
        cap = caps[m]
        allowed = [f for f in range(4) if cap['speed_mask'] >> f & 1]
        f0 = allowed[0] if allowed else 0
        if cap['temp_min'] >= 0:
            temps = range(cap['temp_min'], cap['temp_max'] + 1)
            if len({frame(m, t, f0) for t in temps}) != len(temps):
                raise RuntimeError('IRext %d mode %d: duplicate frames inside %d-%d C' % (remote, m, cap['temp_min'], cap['temp_max']))
        if len(allowed) > 1:
            t0 = min(max(24, cap['temp_min']), cap['temp_max']) if cap['temp_min'] >= 0 else 24
            if len({frame(m, t0, f) for f in allowed}) != len(allowed):
                raise RuntimeError('IRext %d mode %d: duplicate frames across fans %s' % (remote, m, allowed))
    reshaped = frames
    vertical = not np.array_equal(np.take(reshaped, 0, axis=4), np.take(reshaped, 1, axis=4))
    return {'min': lo, 'max': hi, 'modes': modes, 'fans': fans, 'vertical': vertical, 'horizontal': False}, caps

def reduce(matrix, remote):
    graph = g.Graph(DIMS)
    roots = [graph.build(matrix[:, i]) for i in range(matrix.shape[1])]
    coordinates = np.indices(DIMS).reshape(len(DIMS), -1).T
    evaluated = {}
    for col, root in enumerate(roots):
        if root < 0:
            assert np.all(matrix[:, col] == -root - 1); continue
        if root not in evaluated:
            evaluated[root] = np.array([graph.evaluate(root, x) for x in coordinates], dtype=np.uint32)
        if not np.array_equal(evaluated[root], matrix[:, col]):
            raise AssertionError('Graph mismatch IRext %d column %d' % (remote, col))
    return roots, graph.nodes

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--core', type=Path, required=True)
    ap.add_argument('--binaries', type=Path, required=True)
    ap.add_argument('--work', type=Path, required=True)
    ap.add_argument('--cc', default='gcc')
    ap.add_argument('--output', type=Path, default=Path('src/ac/catalog_data'))
    ap.add_argument('--update-hashes', action='store_true')
    args = ap.parse_args()
    config = json.loads(SOURCES.read_text(encoding='utf-8'))
    digest = core_digest(args.core)
    if args.update_hashes:
        config['core_sha256'] = digest
    elif config.get('core_sha256') != digest:
        raise RuntimeError('IRext decoder sources differ from irext_sources.json; review, then rerun with --update-hashes')
    work = args.work / 'irext'; work.mkdir(parents=True, exist_ok=True)
    exe = build(args.core.resolve(), work.resolve(), args.cc)
    hashes = config.setdefault('binary_sha256', {})
    captured, modules = {}, {}
    for remote in sorted({r for b in config['brands'] for r in b['remotes']}):
        binary = args.binaries / ('irda_new_ac_%d.bin' % remote)
        bin_hash = hashlib.sha256(binary.read_bytes()).hexdigest()
        if args.update_hashes:
            hashes[str(remote)] = bin_hash
        elif hashes.get(str(remote)) != bin_hash:
            raise RuntimeError('IRext binary %d differs from irext_sources.json' % remote)
        raw = work / ('remote_%d.bin' % remote)
        caps_path = work / ('remote_%d.json' % remote)
        subprocess.run([str(exe), str(binary), str(raw), str(caps_path)], check=True, stdout=subprocess.DEVNULL)
        matrix = load(raw)
        info, caps = describe(matrix, remote, json.loads(caps_path.read_text(encoding='utf-8')))
        roots, nodes = reduce(matrix, remote)
        module = 'irext_%d' % remote
        text = ('-- Generated from IRext decoder %s and %s/irda_new_ac_%d.bin; EXPERIMENTAL. '
                'IRext is MIT-licensed (licenses/IRext-MIT.txt).\n' % (config['core'][:10], config['binaries'], remote))
        text += g.lua_graph_data(DIMS, roots, nodes)
        (args.output / (module + '.lua')).write_bytes(text.encode('utf-8'))
        captured[remote] = (raw, matrix, info, len(nodes), len(text), bin_hash)
        print('IRext', remote, 'modes', info['modes'], 'fans', info['fans'], 'C', info['min'], info['max'],
              'nodes', len(nodes), 'Lua bytes', len(text), flush=True)
    manifest_path = Path('tools/ac_catalog/manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))['protocols']
    manifest = [e for e in manifest if not e['protocol'].startswith('IREXT_')]
    for brand in config['brands']:
        entry = {'protocol': brand['protocol'], 'models': []}
        for remote in brand['remotes']:
            raw, matrix, info, nodes, size, bin_hash = captured[remote]
            # verify.py reads work/<capture>/<PROTOCOL>_<value>.bin
            shutil.copyfile(raw, work / ('%s_%d.bin' % (brand['protocol'], remote)))
            entry['models'].append(dict(info, value=remote, name='IRext %d' % remote, module='irext_%d' % remote,
                rows=len(matrix), nodes=nodes, bytes=size, sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),
                capture='irext', source={'type': 'irext', 'remote': remote, 'brand': brand['brand'],
                'brand_ko': brand['ko'], 'core': config['core'], 'binaries': config['binaries'], 'binary_sha256': bin_hash}))
        manifest.append(entry)
    manifest.sort(key=lambda e: e['protocol'])
    if args.update_hashes:
        SOURCES.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    manifest_path.write_text(json.dumps({'revision': g.REVISION, 'source_sha256': g.SOURCE_SHA256,
                                         'protocols': manifest}, indent=2) + '\n', encoding='utf-8', newline='\n')
    g.finalize(manifest, args.output)

if __name__ == '__main__':
    main()
