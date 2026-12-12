"""Read a .glb back and check what the web app relies on. Plain Python 3, no dependencies.

    python3 art/mascot/inspect_glb.py web/public/mascot/glow-crab.glb

Prints size, triangles, materials, bones, animations (with durations) and the glow_* extras, and lists problems:
over budget (500 KB, 3000 triangles, textures over 512 px), a missing action, or a looping action whose last
frame is not its first (a visible hitch every loop).
"""
import json
import struct
import sys
from pathlib import Path

MAX_BYTES, MAX_TRIANGLES = 500 * 1024, 3000
REQUIRED = {'Walk': True, 'Idle': True, 'Celebrate': False}   # name -> must loop seamlessly
SIZES = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def read(path):
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from('<4sII', data, 0)
    if magic != b'glTF' or length != len(data):
        raise ValueError(f'{path} is not a valid .glb')
    off, chunks = 12, {}
    while off < len(data):
        n, kind = struct.unpack_from('<I4s', data, off)
        chunks[kind] = data[off + 8:off + 8 + n]
        off += 8 + n
    return data, json.loads(chunks[b'JSON']), chunks.get(b'BIN\x00', b'')


def floats(gltf, binary, index):
    """An accessor's float values, as a list of tuples."""
    acc = gltf['accessors'][index]
    view = gltf['bufferViews'][acc['bufferView']]
    if acc['componentType'] != 5126:
        raise ValueError('only float accessors are read here')
    width = SIZES[acc['type']]
    stride = view.get('byteStride', 4 * width)
    base = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
    return [struct.unpack_from(f'<{width}f', binary, base + i * stride) for i in range(acc['count'])]


def inspect(path):
    data, gltf, binary = read(path)
    problems = []
    tris = 0
    for mesh in gltf.get('meshes', []):
        for prim in mesh['primitives']:
            if prim.get('mode', 4) != 4:
                problems.append(f'mesh {mesh.get("name")}: a primitive is not triangles')
            ref = prim.get('indices', prim['attributes']['POSITION'])
            tris += gltf['accessors'][ref]['count'] // 3
    images = gltf.get('images', [])
    for img in images:
        problems.append(f'texture {img.get("name")}: the mascot uses flat colours, no textures expected')

    anims = {}
    for anim in gltf.get('animations', []):
        end, seams = 0.0, []
        for ch in anim['channels']:
            sampler = anim['samplers'][ch['sampler']]
            times = floats(gltf, binary, sampler['input'])
            values = floats(gltf, binary, sampler['output'])
            end = max(end, times[-1][0])
            if sampler.get('interpolation', 'LINEAR') == 'CUBICSPLINE':
                values = values[1::3]
            first, last = values[0], values[-1]
            if ch['target']['path'] == 'rotation':     # q and -q are the same rotation
                gap = 1 - abs(sum(a * b for a, b in zip(first, last)))
            else:
                gap = max(abs(a - b) for a, b in zip(first, last))
            seams.append(gap)
        anims[anim['name']] = {'duration_s': round(end, 4), 'channels': len(anim['channels']),
                               'loop_gap': round(max(seams) if seams else 0.0, 6)}

    for name, loops in REQUIRED.items():
        if name not in anims:
            problems.append(f'animation {name} is missing')
        elif loops and anims[name]['loop_gap'] > 1e-3:
            problems.append(f'animation {name}: last frame differs from the first by {anims[name]["loop_gap"]}')
    if len(data) > MAX_BYTES:
        problems.append(f'{len(data)} bytes, over the {MAX_BYTES} byte budget')
    if tris > MAX_TRIANGLES:
        problems.append(f'{tris} triangles, over the {MAX_TRIANGLES} budget')

    skins = gltf.get('skins', [])
    extras = {}
    for node in gltf.get('nodes', []):
        for k, v in node.get('extras', {}).items():
            if k.startswith('glow_'):
                extras[k] = v
    if 'glow_walk_speed' not in extras:
        problems.append('glow_walk_speed is missing (the web app needs it so the feet do not slide)')
    return {
        'file': str(path), 'bytes': len(data), 'kb': round(len(data) / 1024, 1), 'triangles': tris,
        'materials': [m.get('name') for m in gltf.get('materials', [])],
        'bones': len(skins[0]['joints']) if skins else 0,
        'animations': anims, 'extras': extras, 'images': len(images), 'problems': problems,
    }


if __name__ == '__main__':
    report = inspect(sys.argv[1] if len(sys.argv) > 1 else 'web/public/mascot/glow-crab.glb')
    print(json.dumps(report, indent=1, ensure_ascii=False))
    sys.exit(1 if report['problems'] else 0)
