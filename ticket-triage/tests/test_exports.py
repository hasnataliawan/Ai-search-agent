"""The n8n workflow and Power Automate templates must match the Python source.

If this fails, run:  python tools/build_exports.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_exports  # noqa: E402


def test_n8n_workflow_is_up_to_date():
    committed = json.loads((ROOT / "n8n" / "ticket-triage.workflow.json").read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(build_exports.build(), ensure_ascii=False))


def test_power_automate_templates_are_up_to_date():
    for name, content in build_exports.power_automate_templates().items():
        committed = json.loads((ROOT / "power-automate" / name).read_text(encoding="utf-8"))
        assert committed == json.loads(json.dumps(content, ensure_ascii=False)), name


def test_n8n_nodes_are_connected_in_order():
    wf = build_exports.build()
    names = [n["name"] for n in wf["nodes"]]
    for a, b in zip(names, names[1:]):
        assert wf["connections"][a]["main"][0][0]["node"] == b
