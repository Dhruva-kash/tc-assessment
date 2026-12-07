"""Standard-vs-custom classification of templates (and therefore of the definitions they own).

Method (documented in docs/COUNTING_METHODOLOGY.md):

1. Explicit configuration (``--custom-template`` / ``--standard-template``) wins.
2. ``teamcenterTemplate="true"`` in the template's dependency file  -> ``standard``.
3. ``teamcenterTemplate="false"``                                      -> ``custom``, unless a
   declared prefix follows the Siemens product-prefix shape (capital letter, 1-3 lowercase
   letters, one digit: ``Fnd0``, ``Aut0``, ``Dma1`` ...). That contradicts the flag, so the
   template is classified ``unknown`` and a warning is raised for a human to confirm.
   (Observed in the reference install: ``aut0authorizationaws`` is flagged ``false`` but uses
   prefix ``Aut0``.)
4. No flag available                                                  -> ``unknown``.
"""

from __future__ import annotations

import re

from .sources.bmide import TemplateInfo

SIEMENS_PREFIX_SHAPE = re.compile(r"^[A-Z][a-z]{1,3}[0-9]$")


def classify_templates(templates: list[TemplateInfo], custom: set[str], standard: set[str],
                       warnings: list[dict]) -> None:
    for t in templates:
        if t.name in custom and t.name in standard:
            t.classification = "unknown"
            t.classification_evidence = ["configured as both custom and standard"]
            warnings.append({"code": "CLASSIFICATION_CONFIG_CONFLICT", "template": t.name,
                             "message": "template listed as both custom and standard in configuration"})
        elif t.name in custom:
            t.classification = "custom"
            t.classification_evidence = ["configured: --custom-template"]
        elif t.name in standard:
            t.classification = "standard"
            t.classification_evidence = ["configured: --standard-template"]
        elif t.teamcenter_template is True:
            t.classification = "standard"
            t.classification_evidence = ["dependency teamcenterTemplate=\"true\""]
        elif t.teamcenter_template is False:
            siemens_like = [p for p in t.prefixes if SIEMENS_PREFIX_SHAPE.match(p)]
            if siemens_like:
                t.classification = "unknown"
                t.classification_evidence = [
                    "dependency teamcenterTemplate=\"false\"",
                    f"prefix {siemens_like} matches Siemens product-prefix shape",
                ]
                warnings.append({
                    "code": "TEMPLATE_CLASSIFICATION_CONFLICT", "template": t.name,
                    "message": (f"teamcenterTemplate=false but prefix {siemens_like} looks like a Siemens "
                                "product prefix; classified 'unknown'. Confirm with --custom-template or "
                                "--standard-template."),
                })
            else:
                t.classification = "custom"
                t.classification_evidence = ["dependency teamcenterTemplate=\"false\"",
                                             f"prefixes {t.prefixes} are not Siemens product-prefix shaped"]
        else:
            t.classification = "unknown"
            t.classification_evidence = ["no teamcenterTemplate flag available"]
