"""Mesh-based selection outlines for Enginebay'N3.

The outline is computed from the real triangles of a node (and the meshes in
its child branch), transformed through the public properties.  Closed meshes
draw their silhouette — edges where a front-facing triangle meets a back-facing
one — and open meshes draw their boundary.  Nothing here becomes engine content.
"""

from __future__ import annotations

from collections import defaultdict

from .enginebay_widgets import supports

IDENTITY = [[1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0]]


def multiply(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)]
            for i in range(4)]


def rotation_matrix(rotation):
    x = getattr(rotation, "x", 0.0) if rotation is not None else 0.0
    y = getattr(rotation, "y", 0.0) if rotation is not None else 0.0
    z = getattr(rotation, "z", 0.0) if rotation is not None else 0.0
    w = getattr(rotation, "w", 1.0) if rotation is not None else 1.0
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return [
        [1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)],
        [2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)],
        [2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)],
    ]


def triple(value, default=(0.0, 0.0, 0.0)):
    if value is None:
        return default
    if hasattr(value, "x") and hasattr(value, "y") and hasattr(value, "z"):
        return (value.x, value.y, value.z)
    try:
        return (value[0], value[1], value[2])
    except (TypeError, IndexError):
        return default


def node_matrix(node):
    position = triple(getattr(node, "position", None))
    scale = triple(getattr(node, "scale", None), (1.0, 1.0, 1.0)) \
        if supports(node, "scale") else (1.0, 1.0, 1.0)
    rotation = rotation_matrix(getattr(node, "rotation", None)) \
        if supports(node, "rotation") else rotation_matrix(None)
    return [
        [rotation[0][0] * scale[0], rotation[0][1] * scale[1],
         rotation[0][2] * scale[2], position[0]],
        [rotation[1][0] * scale[0], rotation[1][1] * scale[1],
         rotation[1][2] * scale[2], position[1]],
        [rotation[2][0] * scale[0], rotation[2][1] * scale[1],
         rotation[2][2] * scale[2], position[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]


def transform_point(matrix, point):
    x, y, z = triple(point)
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z + matrix[0][3],
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z + matrix[1][3],
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z + matrix[2][3],
    )


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def subtract(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mesh_silhouette(world_points, indices, camera_position):
    """Edges where the surface turns away, plus open-mesh boundary edges."""
    edges = defaultdict(list)
    for index in range(0, len(indices) - 2, 3):
        a, b, c = indices[index], indices[index + 1], indices[index + 2]
        if a >= len(world_points) or b >= len(world_points) or c >= len(world_points):
            continue
        p, q, r = world_points[a], world_points[b], world_points[c]
        normal = cross(subtract(q, p), subtract(r, p))
        if dot(normal, normal) < 1e-12:
            # Pole triangles of generated spheres collapse to a point.
            continue
        centre = ((p[0] + q[0] + r[0]) / 3,
                  (p[1] + q[1] + r[1]) / 3,
                  (p[2] + q[2] + r[2]) / 3)
        facing = dot(normal, subtract(centre, camera_position)) > 0
        for u, v in ((a, b), (b, c), (c, a)):
            edges[(min(u, v), max(u, v))].append(facing)
    return [key for key, faces in edges.items()
            if (len(faces) > 1 and len(set(faces)) > 1)
            or (len(faces) == 1 and len(indices) // 3 <= 12)]


def world_matrix(node):
    chain = []
    current = node
    seen = set()
    while current is not None and supports(current, "name"):
        chain.append(current)
        parent = getattr(current, "parent", None)
        if parent is None or parent is current or id(parent) in seen:
            break
        if getattr(parent, "id", -1) == 0:
            break
        seen.add(id(parent))
        current = parent
    matrix = IDENTITY
    for ancestor in reversed(chain):
        matrix = multiply(matrix, node_matrix(ancestor))
    return matrix


def ray_triangle(origin, direction, p, q, r):
    edge1 = subtract(q, p)
    edge2 = subtract(r, p)
    h = cross(direction, edge2)
    a = dot(edge1, h)
    if abs(a) < 1e-9:
        return None
    inverse = 1.0 / a
    s = subtract(origin, p)
    u = inverse * dot(s, h)
    if u < 0 or u > 1:
        return None
    cross2 = cross(s, edge1)
    v = inverse * dot(direction, cross2)
    if v < 0 or u + v > 1:
        return None
    t = inverse * dot(edge2, cross2)
    return t if t > 1e-4 else None


def ray_hit_mesh(origin, direction, node, max_triangles: int = 4000):
    """Nearest ray distance against the node's real triangles, or None."""
    if not supports(node, "mesh"):
        return None
    try:
        local = list(node.mesh.positions)
        indices = list(node.mesh.indices)
    except Exception:
        return None
    if not local or not indices:
        return None
    matrix = world_matrix(node)
    points = [transform_point(matrix, point) for point in local]
    nearest = None
    for index in range(0, min(len(indices), max_triangles * 3) - 2, 3):
        a, b, c = indices[index], indices[index + 1], indices[index + 2]
        if a >= len(points) or b >= len(points) or c >= len(points):
            continue
        hit = ray_triangle(origin, direction, points[a], points[b], points[c])
        if hit is not None and (nearest is None or hit < nearest):
            nearest = hit
    return nearest


def outline_edges(root, project, camera_position=(0.0, 0.0, 0.0),
                  max_edges: int = 900, max_vertices: int = 2500):
    """Return projected silhouette segments of the real mesh, children included."""
    segments = []

    def walk(node, parent_matrix):
        if not supports(node, "name") or not supports(node, "position"):
            return
        if str(getattr(node, "name", "")).startswith("__EB_"):
            return
        if supports(node, "visible") and not node.visible:
            return
        world = multiply(parent_matrix, node_matrix(node))
        if supports(node, "mesh"):
            try:
                mesh = node.mesh
                local = list(mesh.positions)[:max_vertices]
                indices = list(mesh.indices)
            except Exception:
                local, indices = [], []
            if local and indices:
                world_points = [transform_point(world, point) for point in local]
                projected = []
                for point in world_points:
                    try:
                        projected.append(project(point))
                    except Exception:
                        projected.append(None)
                for u, v in mesh_silhouette(world_points, indices, camera_position):
                    if len(segments) >= max_edges:
                        return
                    p, q = projected[u], projected[v]
                    if p is not None and q is not None:
                        segments.append((p, q))
        for child in (getattr(node, "children", []) or []
                      if supports(node, "children") else []):
            walk(child, world)

    walk(root, IDENTITY)
    return segments
