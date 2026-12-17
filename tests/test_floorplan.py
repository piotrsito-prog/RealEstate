"""Potencjał podziału z rzutu (LLM-08, CALC-11) — bez sieci i bez modelu."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from realestate.cli import app as cli_app
from realestate.db.session import engine_for, session_factory
from realestate.llm.floorplan import FloorplanAssessor, assessment_schema
from realestate.services import floorplan as fp
from realestate.services import jobs
from realestate.services import listing_query as lq
from realestate.services.properties import effective_value
from realestate.web import create_app

from .conftest import write_config
from .test_matching import NOW
from .test_recalc import sale

OK = {
    "is_floorplan": True, "entrance_position": "ściana południowa, środek",
    "bathroom_position": "ściana północna, środek", "wc_position": None,
    "bathroom_opposite_entrance_central": "yes", "split_potential": "yes",
    "reason": "Łazienka naprzeciw wejścia, pokoje po obu stronach.", "confidence": 0.8,
}  # fmt: skip


class FakeAssessor:
    model = "fake-vision"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[tuple[int, str]] = []

    def assess_raw(self, image, suffix, context):
        self.calls.append((len(image), suffix))
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


class FakeImages:
    def __init__(self):
        self.urls: list[str] = []

    def get(self, url):
        self.urls.append(url)
        return b"\x89PNG-plan", ".png"

    def close(self):
        pass


def with_snapshot(cfg, p, snap: dict, portal_id="s1"):
    lst = p.listings[0]
    rel = Path("otodom") / f"{portal_id}.json"
    path = cfg.snapshot_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap), encoding="utf-8")
    lst.raw_snapshot_ref = rel.as_posix()
    return p


PLAN = {"floorPlans": ["https://img/plan1"], "images": []}


def test_floorplan_url_variants():
    assert fp.floorplan_url(PLAN) == "https://img/plan1"
    imgs = {"images": [{"url": "https://img/a", "isFloorPlan": False},
                       {"url": "https://img/b", "isFloorPlan": True}]}  # fmt: skip
    assert fp.floorplan_url(imgs) == "https://img/b"
    assert fp.floorplan_url({"floorPlans": [], "images": [{"url": "x"}]}) is None
    assert fp.floorplan_url({"floorPlans": [{"url": "https://img/c"}]}) == "https://img/c"


def test_analyze_saves_result_and_caches_image(session, cfg):
    p = with_snapshot(cfg, sale(session, 1, area=55), PLAN)
    session.commit()
    images, model = FakeImages(), FakeAssessor(OK)
    r = fp.analyze_floorplans(session, cfg, model, images, [p.id], now=NOW)
    assert (r.checked, r.failed) == (1, 0)
    assert p.split_potential == "yes" and "naprzeciw" in p.split_reason
    assert p.split_floorplan_url == "https://img/plan1" and p.split_checked_at == NOW
    assert p.split_raw["model"] == "fake-vision"
    assert (fp.plan_dir(cfg) / "otodom" / "s1.png").read_bytes() == b"\x89PNG-plan"
    # ocenione — bez force pomijane; z force — ponownie, obraz z pamięci podręcznej
    assert fp.analyze_floorplans(session, cfg, model, images, [p.id], now=NOW).checked == 0
    fp.analyze_floorplans(session, cfg, model, images, [p.id], force=True, now=NOW)
    assert len(images.urls) == 1 and len(model.calls) == 2


def test_invalid_json_retried_then_failed(session, cfg):
    p = with_snapshot(cfg, sale(session, 1, area=55), PLAN)
    session.commit()
    model = FakeAssessor({"split_potential": "maybe"}, {"bad": 1})
    r = fp.analyze_floorplans(session, cfg, model, FakeImages(), [p.id], now=NOW)
    assert r.failed == 1 and len(model.calls) == 2 and p.split_potential is None
    assert p.split_reason == "odpowiedź modelu niepoprawna"


def test_retry_succeeds(session, cfg):
    p = with_snapshot(cfg, sale(session, 1, area=55), PLAN)
    session.commit()
    model = FakeAssessor({"bad": 1}, OK)
    r = fp.analyze_floorplans(session, cfg, model, FakeImages(), [p.id], now=NOW)
    assert r.checked == 1 and p.split_raw["attempts"] == 2


@pytest.mark.parametrize(("area", "ok"), [(44, False), (45, True), (80, True), (81, False)])
def test_area_range(session, cfg, area, ok):
    p = with_snapshot(cfg, sale(session, 1, area=area), PLAN)
    session.commit()
    r = fp.analyze_floorplans(session, cfg, FakeAssessor(OK), FakeImages(), [p.id], now=NOW)
    assert (r.checked, r.skipped_area) == ((1, 0) if ok else (0, 1))


def test_no_plan_and_not_floorplan(session, cfg):
    a = with_snapshot(cfg, sale(session, 1, area=55), {"floorPlans": []}, "s1")
    b = with_snapshot(cfg, sale(session, 2, area=55), PLAN, "s2")
    session.commit()
    model = FakeAssessor(OK | {"is_floorplan": False, "split_potential": "no"})
    r = fp.analyze_floorplans(session, cfg, model, FakeImages(), None, now=NOW)
    assert (r.no_plan, r.checked) == (1, 1) and len(model.calls) == 1
    assert a.split_reason == fp.NO_PLAN and a.split_checked_at == NOW
    assert b.split_potential == "uncertain" and b.split_reason.startswith("to nie rzut")


def test_assessor_command_and_temp_file(cfg):
    seen = {}

    def run(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw["cwd"]
        seen["files"] = os.listdir(kw["cwd"])
        seen["input"] = kw["input"]
        out = {"type": "result", "is_error": False, "structured_output": OK,
               "modelUsage": {"claude-sonnet-x": {}}}  # fmt: skip
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(out), stderr="")

    a = FloorplanAssessor(cfg.llm, "sonnet", run=run)
    assert a.assess_raw(b"img", ".jpg", "metraż: 55") == OK
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "Read" and cmd[cmd.index("--model") + 1] == "sonnet"
    assert seen["files"] == ["plan.jpg"] and "plan.jpg" in seen["input"]
    assert not os.path.exists(seen["cwd"])  # katalog tymczasowy usunięty
    assert a.model == "claude-sonnet-x"
    assert set(assessment_schema()["required"]) >= {"split_potential", "reason"}


# --- WWW ---------------------------------------------------------------------------------


class Launcher:
    def __init__(self):
        self.calls = []

    def __call__(self, session, cfg, kind, property_id=None, extra_args=()):
        self.calls.append((kind.value, property_id, list(extra_args)))
        return jobs.start(session, cfg, kind, jobs.JobTrigger.WEB,
                          args=jobs.command_args(kind, property_id, extra_args),
                          pid=os.getpid())  # fmt: skip


@pytest.fixture
def web(session, cfg):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    app.state.launch = Launcher()
    with TestClient(app) as c:
        yield c, app.state.launch


def test_checkbox_defaults(web, session):
    c, _ = web
    p = sale(session, 1, area=55)
    session.commit()
    jobs_html = c.get("/jobs").text
    assert 'name="floorplan" value="true" checked> analizuj rzut' in jobs_html
    detail = c.get(f"/properties/{p.id}").text
    assert 'name="floorplan" value="true"> także rzut' in detail
    assert "Potencjał podziału (rzut)" in detail and "nie sprawdzono" in detail


def test_launch_args(web, session):
    c, launcher = web
    p = sale(session, 1, area=55)
    session.commit()
    c.post(f"/properties/{p.id}/analyze", data={})
    assert launcher.calls[-1] == ("analyze", p.id, [])


def test_launch_args_with_floorplan(web, session):
    c, launcher = web
    p = sale(session, 1, area=55)
    session.commit()
    c.post(f"/properties/{p.id}/analyze", data={"floorplan": "true"})
    assert launcher.calls[-1] == ("analyze", p.id, ["--floorplan"])


def test_jobs_form_floorplan_args(web, session):
    c, launcher = web
    c.post("/jobs", data={"kind": "analyze", "since": "", "floorplan": "true"})
    assert launcher.calls[-1][2] == ["--floorplan"]


def test_cli_args_for_property_job():
    assert jobs.command_args(jobs.JobKind.ANALYZE, 5, ["--floorplan"]) == [
        "analyze", "--property", "5", "--force", "--floorplan"]  # fmt: skip


def test_list_flag_filter_and_override(web, session, cfg):
    c, _ = web
    a, b = sale(session, 1, area=55), sale(session, 2, area=56)
    a.split_potential, a.split_checked_at = "yes", NOW
    session.commit()
    rows = lq.query(session, cfg, lq.Criteria(split=["yes"]), now=NOW).rows
    assert [r.id for r in rows] == [a.id] and "split" in rows[0].flags
    rows = lq.query(session, cfg, lq.Criteria(split=["unchecked"]), now=NOW).rows
    assert [r.id for r in rows] == [b.id]
    assert "podział?" in c.get("/properties?split=yes").text
    # korekta ręczna
    r = c.post(f"/properties/{a.id}/edit", data={"split_potential": "no"})
    assert r.status_code == 200 and "ręcznie" in r.text
    session.expire_all()
    assert effective_value(a, "split_potential") == "no"
    d = c.get(f"/api/v1/properties/{a.id}").json()["split"]
    assert d["potential"] == "no" and d["model_potential"] == "yes" and d["overridden"]


# --- CLI ---------------------------------------------------------------------------------


def test_cli_analyze_floorplan(tmp_path, monkeypatch):
    from realestate import cli
    from realestate.config import load_config
    from realestate.services import db_admin

    path = write_config(tmp_path)
    cfg = load_config(path)
    engine = engine_for(cfg)
    db_admin.upgrade(cfg.db_url)
    with session_factory(engine)() as s:
        p = with_snapshot(cfg, sale(s, 1, area=55), PLAN)
        s.commit()
        pid = p.id
    engine.dispose()
    model = FakeAssessor(OK)
    monkeypatch.setattr(cli, "make_floorplan_assessor", lambda cfg: model)
    monkeypatch.setattr(cli, "make_image_fetcher", lambda cfg: FakeImages())
    runner = CliRunner()
    r = runner.invoke(cli_app, ["--config", str(path), "analyze-floorplan"])
    assert r.exit_code == 2
    r = runner.invoke(cli_app, ["--config", str(path), "analyze-floorplan", "--property", str(pid)])
    assert r.exit_code == 0, r.output
    assert "ocenione: 1" in r.output and len(model.calls) == 1
    r.output.encode("cp1250")
