"""Compare BMIDE project sources against the deployed copy of the same template."""

from __future__ import annotations

from ..sources.bmide import RawElement


def compare(project: list[RawElement], deployed: list[RawElement] | None) -> dict:
    if deployed is None:
        return {"deployed": False, "added_in_project": sorted(e.locator() for e in project),
                "removed_in_project": [], "in_sync": False}
    p = {}
    for e in project:
        p.setdefault(e.signature(), e)
    d = {}
    for e in deployed:
        d.setdefault(e.signature(), e)
    added = sorted(p[s].locator() for s in p.keys() - d.keys())
    removed = sorted(d[s].locator() for s in d.keys() - p.keys())
    return {"deployed": True, "added_in_project": added, "removed_in_project": removed,
            "in_sync": not added and not removed}
