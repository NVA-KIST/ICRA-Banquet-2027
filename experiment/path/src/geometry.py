"""Generate a closed photo-textured candy with a real, known groove (SI units)."""
import json
from pathlib import Path
import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def experiment_root(config_path):
    """Resolve a synthetic experiment from its local config/ file."""
    return Path(config_path).resolve().parents[1]


def curve_distance(points, curve, chunk=2048):
    """Exact point-to-polyline distance, not nearest sampled vertex distance."""
    a, b = curve[:-1], curve[1:]
    delta = b-a
    denominator = np.maximum(np.sum(delta*delta, axis=1), 1e-20)
    result = np.empty(len(points))
    for start in range(0, len(points), chunk):
        offsets = points[start:start+chunk, None, :] - a[None, :, :]
        t = np.clip(np.sum(offsets*delta, axis=2)/denominator, 0, 1)
        result[start:start+chunk] = np.sqrt(np.min(np.sum((offsets-t[..., None]*delta)**2, axis=2), axis=1))
    return result


def prepare(config_path):
    cfg = json.loads(Path(config_path).read_text())
    data = experiment_root(config_path)/'data'/cfg['sample']
    curve = np.array(json.loads((data/'source_path.json').read_text())['xy_m'])
    radius = cfg['diameter_mm']/2000
    count = int(np.ceil(2*radius/(cfg['mesh_spacing_mm']/1000)))+1
    axis = np.linspace(-radius, radius, count)
    x, y = np.meshgrid(axis, axis)
    inside = x*x+y*y <= radius*radius
    cells = inside[:-1, :-1]&inside[1:, :-1]&inside[:-1, 1:]&inside[1:, 1:]
    iy, ix = np.nonzero(cells)
    quads = np.column_stack([iy*count+ix, iy*count+ix+1, (iy+1)*count+ix+1, (iy+1)*count+ix])
    used, remap = np.unique(quads, return_inverse=True)
    quads = remap.reshape(-1, 4)
    xy = np.column_stack([x.ravel()[used], y.ravel()[used]])
    distances = curve_distance(xy, curve)
    rho = np.linalg.norm(xy, axis=1)
    half = cfg['center_thickness_mm']/2000
    edge = cfg['edge_thickness_mm']/2000
    band = cfg['rim_width_mm']/1000
    t = np.clip((radius-rho)/band, 0, 1)
    base = edge+(half-edge)*np.sqrt(1-(1-t)**2)
    half_width = cfg['groove_width_mm']/2000
    groove = np.where(distances < half_width, cfg['groove_depth_mm']/1000 * .5*(1+np.cos(np.pi*np.minimum(distances/half_width, 1))), 0)
    vertices = np.vstack([np.column_stack([xy, base-groove]), np.column_stack([xy, -base])]).astype('float32')
    top = np.vstack([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
    n = len(xy)
    edges = quads[:, [[0, 1], [1, 2], [2, 3], [3, 0]]].reshape(-1, 2)
    _, first, frequency = np.unique(np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True)
    boundary = edges[first[frequency == 1]]
    walls = np.vstack([np.column_stack([boundary[:, 0], boundary[:, 0]+n, boundary[:, 1]+n]),
                       np.column_stack([boundary[:, 0], boundary[:, 1]+n, boundary[:, 1]])])
    faces = np.vstack([top, top[:, ::-1]+n, walls]).astype('int32')
    all_edges = faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
    _, edge_counts = np.unique(np.sort(all_edges, axis=1), axis=0, return_counts=True)
    assert np.all(edge_counts == 2), 'Mesh is not closed'
    triangles = vertices[faces].astype(float)
    volume = np.sum(np.einsum('ij,ij->i', triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2])))/6
    assert volume > 0 and np.max(np.linalg.norm(curve, axis=1))+half_width < radius-band
    np.savez_compressed(data/'geometry.npz', vertices=vertices, faces=faces, top_face_count=len(top), curve_xy_m=curve)
    truth = np.column_stack([curve, np.full(len(curve), half-cfg['groove_depth_mm']/1000)])
    np.save(data/'centerline_gt_world_m.npy', truth)
    info = {'vertices':len(vertices), 'triangles':len(faces), 'closed_edges':True, 'signed_volume_mm3':volume*1e9,
            'maximum_groove_depth_mm':float(groove.max()*1000), 'mesh_spacing_mm':float(axis[1]-axis[0])*1000,
            'centerline_is_synthetic_design_truth':True}
    (data/'geometry_validation.json').write_text(json.dumps(info, indent=2)+'\n')
    print(json.dumps(info), flush=True)


if __name__ == '__main__':
    import sys
    prepare(sys.argv[1])
