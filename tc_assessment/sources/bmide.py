"""Read-only access to BMIDE business-model template XML.

Two source layouts are supported, both verified against a Teamcenter 2312/2406 install:

* **Deployed model** (``TC_DATA/model``): ``master.xml`` lists ``<name>_template.xml`` includes;
  each template has ``<name>_dependency.xml`` (template metadata) and
  ``lang/<name>_template_<locale>.xml`` (display names).  This is the copy of the data model
  that BMIDE deploys to the server.
* **BMIDE project** (``<project>/extensions``): ``dependency.xml``, ``master.xml`` including
  e.g. ``default.xml``, and ``lang/<locale>/*.xml``.  Project content may differ from what is
  deployed (undeployed edits, or templates never deployed).

Nothing here writes to disk or contacts a server.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from ..audit import AuditLogger

NS = "{http://teamcenter.com/BusinessModel/TcBusinessData}"
LANG_NS = "{http://teamcenter.com/BusinessModel/TcBusinessDataLocalization}"
SECTIONS = ("Add", "Change", "Delete")


class SourceError(Exception):
    pass


@dataclass
class RawElement:
    tag: str
    attrib: dict[str, str]
    children: list["RawElement"]
    template: str
    file_ref: str
    section: str
    ordinal: int

    def get(self, key: str, default=None):
        return self.attrib.get(key, default)

    def locator(self) -> str:
        for key in ("name", "typeName", "className", "lovName", "ruleName", "constantName"):
            if key in self.attrib:
                return f"{self.section}/{self.tag}[@{key}='{self.attrib[key]}']#{self.ordinal}"
        return f"{self.section}/{self.tag}#{self.ordinal}"

    def evidence(self) -> dict:
        return {"ref": self.file_ref, "template": self.template, "locator": self.locator()}

    def signature(self) -> tuple:
        """Order-independent structural identity (used for drift and duplicate detection)."""
        return (self.tag, tuple(sorted(self.attrib.items())), tuple(sorted(c.signature() for c in self.children)))


@dataclass
class TemplateInfo:
    name: str
    source_kind: str  # "deployed" | "project"
    root: Path
    template_files: list[Path]
    dependency_file: Path | None
    lang_files: list[Path] = field(default_factory=list)
    display_name: str | None = None
    prefixes: list[str] = field(default_factory=list)
    teamcenter_template: bool | None = None
    optional: bool | None = None
    template_version: str | None = None
    active_release: str | None = None
    guid: str | None = None
    depends_on: list[str] = field(default_factory=list)
    # classification is assigned later by classification.classify_templates
    classification: str = "unknown"
    classification_evidence: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "name": self.name,
            "source_kind": self.source_kind,
            "display_name": self.display_name,
            "prefixes": self.prefixes,
            "teamcenter_template_flag": self.teamcenter_template,
            "optional": self.optional,
            "template_version": self.template_version,
            "active_release": self.active_release,
            "guid": self.guid,
            "depends_on": self.depends_on,
            "classification": self.classification,
            "classification_evidence": self.classification_evidence,
            "files": [str(p) for p in self.template_files],
        }


# ---------------------------------------------------------------------------------------------
# Safe XML loading
# ---------------------------------------------------------------------------------------------

def _guard_file(path: Path, max_bytes: int) -> None:
    if not path.is_file():
        raise SourceError(f"missing file: {path}")
    size = path.stat().st_size
    if size > max_bytes:
        raise SourceError(f"file exceeds size limit ({size} > {max_bytes} bytes): {path}")
    with open(path, "rb") as f:
        head = f.read(8192)
    # BMIDE files never declare a DTD; refuse entity declarations outright (XXE / entity bombs).
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise SourceError(f"refusing XML with DTD/entity declarations: {path}")


def _strip(tag: str) -> str:
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _convert(el: ET.Element, template: str, file_ref: str, section: str, ordinal: int) -> RawElement:
    return RawElement(
        tag=_strip(el.tag),
        attrib=dict(el.attrib),
        children=[_convert(c, template, file_ref, section, ordinal) for c in el],
        template=template,
        file_ref=file_ref,
        section=section,
        ordinal=ordinal,
    )


def iter_template_elements(path: Path, template: str, file_ref: str, max_bytes: int,
                           keep_tags: set[str] | None = None) -> Iterator[RawElement]:
    """Stream top-level definitions (children of Add/Change/Delete) from one template file.

    ``keep_tags`` limits materialization to the listed tags (memory control for large COTS
    templates); ``None`` keeps everything.
    """
    _guard_file(path, max_bytes)
    depth = 0
    section = None
    ordinal = 0
    for event, el in ET.iterparse(str(path), events=("start", "end")):
        if event == "start":
            depth += 1
            if depth == 1 and _strip(el.tag) != "TcBusinessData":
                raise SourceError(f"unexpected root element {_strip(el.tag)!r} in {path}")
            if depth == 2:
                section = _strip(el.tag)
            continue
        depth -= 1
        if depth == 2:
            ordinal += 1
            tag = _strip(el.tag)
            if section in SECTIONS and (keep_tags is None or tag in keep_tags):
                yield _convert(el, template, file_ref, section, ordinal)
            el.clear()
        elif depth == 1:
            el.clear()


def load_localization(path: Path, max_bytes: int) -> dict[str, str]:
    """Return ``{key_id: text}`` from a TcBusinessDataLocalization file."""
    _guard_file(path, max_bytes)
    out: dict[str, str] = {}
    for _, el in ET.iterparse(str(path), events=("end",)):
        if _strip(el.tag) == "key" and el.get("id"):
            out[el.get("id")] = (el.text or "").strip()
            el.clear()
    return out


def _read_dependency(info: TemplateInfo, max_bytes: int) -> None:
    if not info.dependency_file:
        return
    _guard_file(info.dependency_file, max_bytes)
    root = ET.parse(str(info.dependency_file)).getroot()
    a = root.attrib
    info.display_name = a.get("displayName")
    info.prefixes = [p for p in (a.get("prefixes") or "").split(",") if p]
    flag = a.get("teamcenterTemplate")
    info.teamcenter_template = None if flag is None else flag.lower() == "true"
    opt = a.get("optional")
    info.optional = None if opt is None else opt.lower() == "true"
    info.template_version = a.get("currentTemplateVersion")
    info.active_release = a.get("ActiveRelease")
    info.guid = a.get("guid")
    info.depends_on = [
        inc.get("file", "").removesuffix("_template.xml")
        for inc in root if _strip(inc.tag) == "include"
    ]
    if a.get("name") and a.get("name") != info.name:
        raise SourceError(f"dependency name {a.get('name')!r} does not match template {info.name!r}")


def _includes(master: Path) -> list[str]:
    root = ET.parse(str(master)).getroot()
    return [inc.get("file") for inc in root if _strip(inc.tag) == "include" and inc.get("file")]


# ---------------------------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------------------------

def discover_deployed(model_dir: Path, locale: str, max_bytes: int, audit: AuditLogger,
                      warnings: list[dict]) -> list[TemplateInfo]:
    master = model_dir / "master.xml"
    _guard_file(master, max_bytes)
    audit.register_file(master, "deployed_master")
    audit.record_operation("bmide.read_master", "file", "ok", path=str(master))
    templates: list[TemplateInfo] = []
    included = _includes(master)
    for inc in included:
        if not inc.endswith("_template.xml"):
            warnings.append({"code": "UNEXPECTED_INCLUDE", "message": f"master.xml include not a *_template.xml: {inc}"})
            continue
        name = inc.removesuffix("_template.xml")
        dep = model_dir / f"{name}_dependency.xml"
        lang = model_dir / "lang" / f"{name}_template_{locale}.xml"
        info = TemplateInfo(
            name=name, source_kind="deployed", root=model_dir,
            template_files=[model_dir / inc],
            dependency_file=dep if dep.exists() else None,
            lang_files=[lang] if lang.exists() else [],
        )
        if info.dependency_file is None:
            warnings.append({"code": "MISSING_DEPENDENCY_FILE", "template": name,
                             "message": f"{dep.name} not found; template metadata unknown"})
        _read_dependency(info, max_bytes)
        templates.append(info)

    # Cross-check: template files on disk that master.xml does not include.
    on_disk = {p.name.removesuffix("_template.xml") for p in model_dir.glob("*_template.xml")}
    for orphan in sorted(on_disk - {t.name for t in templates}):
        warnings.append({"code": "TEMPLATE_NOT_IN_MASTER", "template": orphan,
                         "message": f"{orphan}_template.xml present but not included by master.xml; not scanned"})
    # Cross-check against TEM's installed list when present.
    tem = model_dir / "installed_templates_tem.txt"
    if tem.is_file():
        audit.register_file(tem, "tem_installed_list")
        installed = {l.strip() for l in tem.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()}
        names = {t.name for t in templates}
        for n in sorted(installed - names):
            warnings.append({"code": "TEM_TEMPLATE_NOT_IN_MASTER", "template": n,
                             "message": "listed in installed_templates_tem.txt but not in master.xml"})
        for n in sorted(names - installed):
            warnings.append({"code": "MASTER_TEMPLATE_NOT_IN_TEM", "template": n,
                             "message": "in master.xml but not in installed_templates_tem.txt"})
    return templates


def discover_project(project_dir: Path, locale: str, max_bytes: int, audit: AuditLogger,
                     warnings: list[dict]) -> TemplateInfo:
    ext = project_dir / "extensions"
    dep = ext / "dependency.xml"
    master = ext / "master.xml"
    _guard_file(dep, max_bytes)
    _guard_file(master, max_bytes)
    name_root = ET.parse(str(dep)).getroot()
    name = name_root.get("name") or project_dir.name
    files = [ext / inc for inc in _includes(master)]
    for f in files:
        if not f.is_file():
            warnings.append({"code": "PROJECT_INCLUDE_MISSING", "template": name, "message": f"include not found: {f}"})
    lang_dir = ext / "lang" / locale
    info = TemplateInfo(
        name=name, source_kind="project", root=project_dir,
        template_files=[f for f in files if f.is_file()],
        dependency_file=dep,
        lang_files=sorted(lang_dir.glob("*.xml")) if lang_dir.is_dir() else [],
    )
    _read_dependency(info, max_bytes)
    audit.register_file(master, "project_master", name)
    return info
