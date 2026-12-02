"""Build an editable TikZ apparatus from named instruments, real ports and tube routes."""
import argparse
from heapq import heappop, heappush
from itertools import pairwise
import json
from math import cos, hypot, isfinite, radians, sin
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PT_PER_CM = 72.27 / 2.54
GAP = 0.14


def records(name):
    return json.loads((ROOT / "catalog" / (name + ".json")).read_text(encoding="utf-8-sig"))


def point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("坐标或偏移须有两个以 cm 为单位的数值")
    xy = tuple(float(v) for v in value)
    if not all(isfinite(v) and abs(v) < 500 for v in xy):
        raise ValueError("坐标超出 TikZ 工作范围")
    return xy


def coord(p):
    return f"({p[0]:.5f},{p[1]:.5f})"


def opts(node, instrument):
    result = []
    for key, value in node.get("options", {}).items():
        if key not in instrument["parameters"] or not re.fullmatch(r"[\w., +%°−-]+", str(value)):
            raise ValueError(f"{instrument['name']} 的参数或参数值无效：{key}")
        text = str(value).lower() if isinstance(value, bool) else str(value)
        result.append("/utopia lab/" + key + "={" + text.replace("%", r"\%") + "}")
    if "rotate" in node:
        angle = float(node["rotate"])
        if not isfinite(angle):
            raise ValueError("旋转角度无效")
        result.append(f"rotate={angle:g}")
    return "[" + ",".join(result) + "]" if result else ""


def measure(nodes, catalog):
    """Probe the drawn anchors after all per-instrument parameters and rotations are applied."""
    tex = [r"\documentclass[tikz]{standalone}", r"\usepackage{utopialabtikz}", r"\makeatletter",
           r"\newdimen\LabX \newdimen\LabY",
           r"\newcommand{\LabPos}[3]{\pgfextractx{\LabX}{\pgfpointanchor{#2}{#3}}\pgfextracty{\LabY}{\pgfpointanchor{#2}{#3}}\typeout{LABPOS/#1/\strip@pt\LabX/\strip@pt\LabY}}",
           r"\begin{document}"]
    for name, node in nodes.items():
        ins = catalog[node["instrument"]]
        tex += [r"\begin{tikzpicture}", r"\begin{scope}[local bounding box=body]",
                r"\pic" + opts(node, ins) + " (obj) {lab/" + ins["id"] + "};", r"\end{scope}"]
        for anchor in ins["anchors"]:
            tex.append(r"\LabPos{" + name + "." + anchor + "}{obj-" + anchor + "}{center}")
        tex += [r"\LabPos{" + name + "._lo}{body}{south west}",
                r"\LabPos{" + name + "._hi}{body}{north east}", r"\end{tikzpicture}"]
    tex.append(r"\end{document}")
    with TemporaryDirectory(prefix="utopia-joints-") as tmp:
        tmp = Path(tmp)
        (tmp / "ports.tex").write_text("\n".join(tex), encoding="utf-8")
        env = dict(os.environ, TEXINPUTS=str(ROOT / "tex") + os.pathsep + os.environ.get("TEXINPUTS", ""))
        proc = subprocess.run(["xelatex", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode", "ports.tex"],
                              cwd=tmp, env=env, capture_output=True, timeout=180)
        if proc.returncode:
            raise ValueError(proc.stdout.decode("utf-8", "replace")[-1500:])
        log = (tmp / "ports.log").read_text(encoding="utf-8", errors="replace")
    return {key: (float(x) / PT_PER_CM, float(y) / PT_PER_CM)
            for key, x, y in re.findall(r"LABPOS/([\w.-]+)/([-.\d]+)/([-.\d]+)", log)}


def add(a, b):
    return a[0] + b[0], a[1] + b[1]


def inside(p, box):
    return box[0] + 1e-7 < p[0] < box[2] - 1e-7 and box[1] + 1e-7 < p[1] < box[3] - 1e-7


def clear(a, b, boxes):
    # Orthogonal segments can run along the edge of the reserved clearance.
    if a[0] == b[0]:
        return not any(l < a[0] < r and max(min(a[1], b[1]), d) < min(max(a[1], b[1]), u)
                       for l, d, r, u in boxes)
    return not any(d < a[1] < u and max(min(a[0], b[0]), l) < min(max(a[0], b[0]), r)
                   for l, d, r, u in boxes)


def leave(p, box, angle):
    walls = [(box[2]-p[0], 0), (box[3]-p[1], 90), (p[0]-box[0], 180), (p[1]-box[1], 270)]
    angle = float(angle) if angle is not None else min(walls)[1]
    if not isfinite(angle):
        raise ValueError("管口方向必须为有限角度")
    dx, dy = cos(radians(angle)), sin(radians(angle))
    hits = []
    if abs(dx) > 1e-8:
        hits.append(((box[2] if dx > 0 else box[0]) - p[0]) / dx)
    if abs(dy) > 1e-8:
        hits.append(((box[3] if dy > 0 else box[1]) - p[1]) / dy)
    length = max(0, min(hits)) + 0.002
    return p[0] + length * dx, p[1] + length * dy


def route(start, end, boxes):
    """Shortest orthogonal route outside apparatus bounds, with a small bend penalty."""
    if start == end:
        return [start]
    xs = sorted({start[0], end[0], *(k for b in boxes for k in (b[0], b[2]))})
    ys = sorted({start[1], end[1], *(k for b in boxes for k in (b[1], b[3]))})
    start_index = xs.index(start[0]), ys.index(start[1])
    queue = [(0, start_index, -1)]
    costs, previous = {(start_index, -1): 0}, {}
    while queue:
        cost, ij, axis = heappop(queue)
        state = (ij, axis)
        if cost != costs[state]:
            continue
        p = xs[ij[0]], ys[ij[1]]
        if p == end:
            path = [p]
            while state in previous:
                state = previous[state]
                i, j = state[0]
                path.append((xs[i], ys[j]))
            return path[::-1]
        for di, dj, new_axis in ((1, 0, 0), (-1, 0, 0), (0, 1, 1), (0, -1, 1)):
            i, j = ij[0]+di, ij[1]+dj
            if not (0 <= i < len(xs) and 0 <= j < len(ys)):
                continue
            q = xs[i], ys[j]
            if any(inside(q, b) for b in boxes) or not clear(p, q, boxes):
                continue
            candidate = cost + hypot(q[0]-p[0], q[1]-p[1]) + (0.22 if axis not in (-1, new_axis) else 0)
            next_state = ((i, j), new_axis)
            if candidate < costs.get(next_state, float("inf")):
                costs[next_state] = candidate
                previous[next_state] = state
                heappush(queue, (candidate, (i, j), new_axis))
    raise ValueError("自动导管没有无碰撞通路。请移动遮挡器材，或按题图提供 via 拐点。")


def simplify(points):
    result = []
    for p in points:
        if result and hypot(p[0]-result[-1][0], p[1]-result[-1][1]) < .00001:
            continue
        while len(result) >= 2:
            a, b = result[-2:]
            dx1, dy1 = b[0]-a[0], b[1]-a[1]
            dx2, dy2 = p[0]-b[0], p[1]-b[1]
            if abs(dx1*dy2-dy1*dx2) > 1e-8 or dx1*dx2+dy1*dy2 < 0:
                break
            result.pop()
        result.append(p)
    return result


def tube_walls(points, source, target, kind):
    # A pair of offset polylines preserves a transparent bore across bends.
    radius = .036 if kind == "glass" else .053
    normals = []
    for a, b in pairwise(points):
        length = hypot(b[0]-a[0], b[1]-a[1])
        normals.append((-(b[1]-a[1])/length, (b[0]-a[0])/length))
    commands = []
    for side in (-radius, radius):
        wall = []
        for index, p in enumerate(points):
            u, v = normals[max(0, index-1)], normals[min(index, len(normals)-1)]
            dot = 1 + u[0]*v[0] + u[1]*v[1]
            if dot < .05:
                raise ValueError("导管在同一点折返，请给弯头留出间距")
            shift = side*(u[0]+v[0])/dot, side*(u[1]+v[1])/dot
            if index in (0, len(points)-1):
                port = source if index == 0 else target
                wall.append("($(" + port.replace(".", "-") + ")+" + coord(shift) + "$)")
            else:
                wall.append(coord(add(p, shift)))
        commands.append(r"\path[lab " + kind + " link,rounded corners=1pt] " + " -- ".join(wall) + ";")
    return commands


def assemble(spec):
    catalog = {r["id"]: r for r in records("instruments")}
    entries = spec["components"]
    nodes = {r["name"]: r for r in entries}
    if not nodes or len(nodes) != len(entries) or any(not re.fullmatch("[A-Za-z][A-Za-z0-9-]{0,22}", n) for n in nodes):
        raise ValueError("器件名称须唯一，并使用简短英文字母、数字或连字符")
    if any(n["instrument"] not in catalog for n in entries):
        raise ValueError("器件必须来自 catalog/instruments.json")
    local = measure(nodes, catalog)
    world, boxes = {}, {}
    result = [r"\begin{tikzpicture}"]
    for name, node in nodes.items():
        ins = catalog[node["instrument"]]
        if "attach" in node:
            target, own = node["attach"]["to"], name + "." + node["attach"]["anchor"]
            if "at" in node or target not in world or own not in local:
                raise ValueError("attach 须指向先放置的具名器口，并指定本器件的锚点")
            anchor = add(world[target], point(node["attach"].get("offset", [0, 0])))
            position = anchor[0]-local[own][0], anchor[1]-local[own][1]
        else:
            position = point(node["at"])
        for port in [*ins["anchors"], "_lo", "_hi"]:
            key = name + "." + port
            world[key] = add(position, local[key])
        lo, hi = world[name + "._lo"], world[name + "._hi"]
        boxes[name] = lo[0]-GAP, lo[1]-GAP, hi[0]+GAP, hi[1]+GAP
        result.append(r"\pic" + opts(node, ins) + f" ({name}) at {coord(position)} {{lab/{ins['id']}}};")
    for link in spec.get("connections", []):
        source, target = link["from"], link["to"]
        if source not in world or target not in world or "._" in source + target:
            raise ValueError(f"找不到器口 {source} 或 {target}")
        kind = link.get("kind", "glass")
        if kind not in ("glass", "hose"):
            raise ValueError("连接形式须为 glass 或 hose")
        a, b = world[source], world[target]
        if "via" in link:
            middle = [point(p) for p in link["via"]]
        else:
            start = leave(a, boxes[source.split(".")[0]], link.get("depart"))
            end = leave(b, boxes[target.split(".")[0]], link.get("arrive"))
            middle = route(start, end, list(boxes.values()))
        points = simplify([a, *middle, b])
        if len(points) < 2:
            continue
        result.extend(tube_walls(points, source, target, kind))
        if link.get("flow"):
            u, v = max(pairwise(points), key=lambda s: hypot(s[1][0]-s[0][0], s[1][1]-s[0][1]))
            left, right = [(u[0]+(v[0]-u[0])*t, u[1]+(v[1]-u[1])*t) for t in (.43, .57)]
            result.append(r"\draw[lab flow] " + coord(left) + "--" + coord(right) + ";")
    return "\n".join([*result, r"\end{tikzpicture}"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", help="组合目录中的模板 ID")
    mode.add_argument("--spec", type=Path, help="自定义器件、锚点及管路 JSON")
    mode.add_argument("--list", action="store_true", help="列出可直接使用的操作装置")
    parser.add_argument("--document", action="store_true", help="输出可单独编译的 TeX")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    if args.spec:
        drawing = assemble(json.loads(args.spec.read_text(encoding="utf-8-sig")))
    else:
        templates = records("chem-assemblies")
        if args.list:
            for t in templates:
                print(t["id"], t["name"])
            return
        matches = [t for t in templates if t["id"] == args.template or args.template == t["name"]]
        if not matches:
            parser.error("未找到组合模板；可使用 --list 查看")
        drawing = matches[0]["example"]
    if args.document:
        drawing = "\n".join([r"\documentclass[border=2mm]{standalone}", r"\usepackage{ctex,utopialabtikz}",
                             r"\begin{document}", drawing, r"\end{document}"])
    if args.output:
        args.output.write_text(drawing + "\n", encoding="utf-8")
    else:
        print(drawing)


if __name__ == "__main__":
    main()
