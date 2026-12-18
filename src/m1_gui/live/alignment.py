"""Top-down setup geometry. Input poses are in metres, display points in mm."""
import numpy as np


def layout(camera_in_board, k, size, surface, candy_mm, board_in_frame):
    camera_in_board = np.asarray(camera_in_board)
    board_in_frame = np.asarray(board_in_frame)

    def transform(points):
        return (np.asarray(points) @ board_in_frame[:3, :3].T + board_in_frame[:3, 3]) * 1000

    origin = camera_in_board[:3, 3]
    axis = camera_in_board[:3, 2]
    direction = board_in_frame[:3, :3] @ axis

    def intersect(ray):
        if surface is None or abs(ray[2]) < 1e-8:
            return None
        distance = (surface - origin[2]) / ray[2]
        return origin + distance * ray if distance > 0 else None

    target = intersect(axis)
    w, h = size
    uv = [[0, 0, 1], [w-1, 0, 1], [w-1, h-1, 1], [0, h-1, 1]]
    rays = camera_in_board[:3, :3] @ np.linalg.solve(np.asarray(k), np.array(uv).T)
    footprint = [intersect(ray) for ray in rays.T]
    board = [[-.13, -.12, 0], [.13, -.12, 0], [.13, .12, 0], [-.13, .12, 0]]
    return dict(
        camera=transform(origin).tolist(), direction=direction.tolist(),
        tilt=float(np.degrees(np.arctan2(-direction[2], np.linalg.norm(direction[:2])))),
        board=transform(board).tolist(),
        target=transform(target).tolist() if target is not None else None,
        footprint=transform(footprint).tolist() if all(p is not None for p in footprint) else [],
        candy=transform(np.asarray(candy_mm)/1000).tolist() if candy_mm is not None else None,
    )
