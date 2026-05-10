from __future__ import annotations

import math
from collections import deque

from src.project_types import LogicalGraph


def _normalize_edges(edges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return sorted({tuple(sorted((int(left), int(right)))) for left, right in edges if left != right})


def _adjacency(nodes: list[int], edges: list[tuple[int, int]]) -> dict[int, set[int]]:
    adjacency = {node: set() for node in nodes}
    for left, right in edges:
        adjacency[left].add(right)
        adjacency[right].add(left)
    return adjacency


def _is_connected(nodes: list[int], edges: list[tuple[int, int]]) -> bool:
    if not nodes:
        return False
    adjacency = _adjacency(nodes, edges)
    seen = {nodes[0]}
    queue: deque[int] = deque([nodes[0]])
    while queue:
        current = queue.popleft()
        for neighbor in adjacency[current]:
            if neighbor not in seen:
                seen.add(neighbor)
                queue.append(neighbor)
    return len(seen) == len(nodes)


def _bipartition(nodes: list[int], edges: list[tuple[int, int]]) -> tuple[bool, tuple[list[int], list[int]]]:
    adjacency = _adjacency(nodes, edges)
    colors: dict[int, int] = {}
    for start in nodes:
        if start in colors:
            continue
        colors[start] = 0
        queue: deque[int] = deque([start])
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                expected = 1 - colors[current]
                if neighbor in colors and colors[neighbor] != expected:
                    return False, ([], [])
                if neighbor not in colors:
                    colors[neighbor] = expected
                    queue.append(neighbor)
    return True, (
        sorted(node for node, color in colors.items() if color == 0),
        sorted(node for node, color in colors.items() if color == 1),
    )


def _is_star_like(nodes: list[int], edges: list[tuple[int, int]]) -> bool:
    if len(nodes) < 4:
        return False
    degrees = {node: 0 for node in nodes}
    for left, right in edges:
        degrees[left] += 1
        degrees[right] += 1
    return max(degrees.values(), default=0) >= len(nodes) - 1


def make_logical_graph(name: str, family: str, nodes: list[int], edges: list[tuple[int, int]]) -> LogicalGraph:
    normalized_edges = _normalize_edges(edges)
    two_colorable, color_classes = _bipartition(nodes, normalized_edges)
    return LogicalGraph(
        name=name,
        family=family,
        nodes=list(nodes),
        edges=normalized_edges,
        color_classes=color_classes,
        is_connected=_is_connected(nodes, normalized_edges),
        is_two_colorable=two_colorable,
        is_star_like=_is_star_like(nodes, normalized_edges),
    )


def _chain(size: int) -> LogicalGraph:
    return make_logical_graph(
        name=f"chain_{size}",
        family="chain",
        nodes=list(range(size)),
        edges=[(index, index + 1) for index in range(size - 1)],
    )


def _ladder(size: int) -> LogicalGraph:
    if size < 4 or size % 2:
        return _chain(size)
    columns = size // 2
    edges: list[tuple[int, int]] = []
    for col in range(columns - 1):
        edges.append((col, col + 1))
        edges.append((columns + col, columns + col + 1))
    for col in range(columns):
        edges.append((col, columns + col))
    return make_logical_graph(name=f"ladder_{size}", family="ladder", nodes=list(range(size)), edges=edges)


def _grid_patch(size: int) -> LogicalGraph:
    rows = int(math.floor(math.sqrt(size)))
    while rows > 1 and size % rows:
        rows -= 1
    cols = math.ceil(size / rows)
    edges: list[tuple[int, int]] = []
    for node in range(size):
        row, col = divmod(node, cols)
        right = node + 1
        down = node + cols
        if col + 1 < cols and right < size:
            edges.append((node, right))
        if row + 1 < rows and down < size:
            edges.append((node, down))
    return make_logical_graph(name=f"grid_{size}", family="grid", nodes=list(range(size)), edges=edges)


def _tree(size: int) -> LogicalGraph:
    edges = [((index - 1) // 2, index) for index in range(1, size)]
    return make_logical_graph(name=f"tree_{size}", family="tree", nodes=list(range(size)), edges=edges)


def _star(size: int) -> LogicalGraph:
    return make_logical_graph(
        name=f"star_{size}",
        family="star",
        nodes=list(range(size)),
        edges=[(0, index) for index in range(1, size)],
    )


def _bell_pairs(size: int) -> LogicalGraph:
    usable_size = size if size % 2 == 0 else size - 1
    return make_logical_graph(
        name=f"bell_pairs_{usable_size}",
        family="bell_pairs",
        nodes=list(range(usable_size)),
        edges=[(index, index + 1) for index in range(0, usable_size, 2)],
    )


def generate_graph_candidates(
    family: str,
    sizes: list[int],
    constraints: dict[str, object] | None = None,
) -> list[LogicalGraph]:
    constraints = constraints or {}
    # Bell-pair benchmarking is intentionally disconnected. Do not silently drop it.
    default_require_connected = family not in {"bell", "bell_pairs"}
    require_connected = bool(constraints.get("require_connected", default_require_connected))
    require_two_colorable = bool(constraints.get("require_two_colorable", True))
    allow_star = bool(constraints.get("allow_star", family in {"star", "ghz"}))
    candidates: list[LogicalGraph] = []
    for size in sizes:
        if size < 2:
            continue
        if family == "chain":
            graph = _chain(size)
        elif family == "ladder":
            graph = _ladder(size)
        elif family in {"grid", "grid_patch"}:
            graph = _grid_patch(size)
        elif family == "tree":
            graph = _tree(size)
        elif family in {"star", "ghz"}:
            graph = _star(size)
        elif family in {"bell", "bell_pairs"}:
            graph = _bell_pairs(size)
        elif family in {"native", "arbitrary"}:
            graph = _grid_patch(size)
        else:
            raise ValueError(f"Unsupported graph family: {family}")
        if require_connected and not graph.is_connected:
            continue
        if require_two_colorable and not graph.is_two_colorable:
            continue
        if graph.is_star_like and not allow_star:
            continue
        candidates.append(graph)
    return candidates


def stabilizer_weights(graph: LogicalGraph) -> list[int]:
    degrees = {node: 0 for node in graph.nodes}
    for left, right in graph.edges:
        degrees[left] += 1
        degrees[right] += 1
    return [degrees[node] + 1 for node in graph.nodes]
