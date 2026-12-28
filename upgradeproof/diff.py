"""Bounded, deterministic structural JSON differences for failed assertions."""


def _scalar_equal(a, b):
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if type(a) is not type(b) and not (
        isinstance(a, (int, float)) and isinstance(b, (int, float))
    ):
        return False
    return a == b


def diff_json(expected, observed, *, max_depth=8, max_items=50):
    """Return up to max_items path differences plus a truncation flag."""
    items = []

    def walk(left, right, path, depth):
        if len(items) >= max_items:
            return
        if depth > max_depth:
            items.append({"path": path, "kind": "depth_limit",
                          "expected": left, "observed": right})
            return
        if type(left) is dict and type(right) is dict:
            for key in sorted(set(left.keys()) | set(right.keys())):
                if len(items) >= max_items:
                    return
                child = f"{path}[{key!r}]"
                if key not in right:
                    items.append({"path": child, "kind": "missing", "expected": left[key]})
                elif key not in left:
                    items.append({"path": child, "kind": "extra", "observed": right[key]})
                else:
                    walk(left[key], right[key], child, depth + 1)
            return
        if type(left) is list and type(right) is list:
            common = min(len(left), len(right))
            for index in range(common):
                if len(items) >= max_items:
                    return
                walk(left[index], right[index], f"{path}[{index}]", depth + 1)
            for index in range(common, len(left)):
                if len(items) >= max_items:
                    return
                items.append({"path": f"{path}[{index}]", "kind": "missing",
                              "expected": left[index]})
            for index in range(common, len(right)):
                if len(items) >= max_items:
                    return
                items.append({"path": f"{path}[{index}]", "kind": "extra",
                              "observed": right[index]})
            return
        if not _scalar_equal(left, right):
            items.append({"path": path, "kind": "changed", "expected": left, "observed": right})

    walk(expected, observed, "$", 0)
    return {"items": items, "truncated": len(items) >= max_items}


def render_diff_html(diff, escape, render_json):
    """Render a small escaped HTML table fragment (no scripts)."""
    rows = []
    for item in diff["items"]:
        expected = render_json(item["expected"]) if "expected" in item else "—"
        observed = render_json(item["observed"]) if "observed" in item else "—"
        rows.append(
            f"<tr><td><code>{escape(item['path'])}</code></td>"
            f"<td>{escape(item['kind'])}</td><td>{expected}</td><td>{observed}</td></tr>"
        )
    note = "<p><small>More differences omitted.</small></p>" if diff["truncated"] else ""
    return (
        '<section class="panel failure"><h2>Semantic differences (first '
        f"{len(diff['items'])})</h2><table><thead><tr><th>Path</th><th>Kind</th>"
        "<th>Expected</th><th>Observed</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>" + note + "</section>"
    )
