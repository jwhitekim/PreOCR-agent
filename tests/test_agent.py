from pathlib import Path

import numpy as np
import pytest

from preocragent.agent import signals as sig
from preocragent.agent.agent import AgentConfig, PreprocessAgent, sample_indices, stack_lines
from preocragent.agent.models import ScriptedModel, parse_json_reply
from preocragent.environment.engines import OcrResult

CONFIG = Path(__file__).resolve().parents[1] / "config/agent/default.yaml"
GOOD = "the pose of the object in the first frame"
BAD = "tha pnse uf tbe ohject im tbe flrst frama"


class FakeEngine:
    """Reads well only after upscaling; binarised images lose most words."""

    def __init__(self):
        self.calls = 0

    def __call__(self, img):
        self.calls += 1
        if img.ndim == 2 and set(np.unique(img)) <= {0, 255}:
            return OcrResult("the", [0.99])
        if img.shape[1] >= 800:
            return OcrResult(GOOD, [0.9])
        return OcrResult(BAD, [0.4])


def lines(n=5):
    rng = np.random.default_rng(0)
    return [(rng.random((48, 400, 3)) * 255).astype(np.uint8) for _ in range(n)]


def make_agent(responses, **overrides):
    cfg = AgentConfig.load(CONFIG)
    cfg = AgentConfig(**{**cfg.__dict__, **overrides})
    model = ScriptedModel(responses, model_id="scripted-test")
    engine = FakeEngine()
    agent = PreprocessAgent(model, engine, "fake", sig.ScoreConfig(0.5, True, 0.0), cfg)
    return agent, model, engine


def plan(*steps, reason="x"):
    return {"degradations": ["blur"], "plan": [{"tool": t, "level": l} for t, l in steps], "reason": reason}


def test_config_loads_temperature_zero_and_templates():
    cfg = AgentConfig.load(CONFIG)
    assert cfg.temperature == 0.0 and cfg.max_plan_steps == 3
    assert {"system_template", "instance_template", "next_step_template"} <= set(cfg.templates)


def test_rollback_then_keep_then_stop():
    agent, model, engine = make_agent([plan(("median", 1)), plan(("resize", 2)), {"stop": True}])
    res = agent.run("p1", lines())
    t = res.trajectory
    tried = [s for s in t["steps"] if "accepted" in s and s["phase"] != "initial"]
    assert [(s["plan"], s["accepted"]) for s in tried] == [("median:1", False), ("resize:2", True)]
    assert res.best.plan_name == "resize:2" and all(r.text == GOOD for r in res.best.results)
    assert t["stop_reason"] == "model_stop"
    assert t["evaluations"] == 3 and res.ocr_calls == 15 == engine.calls
    assert res.vlm_calls == 3 and t["model_id"] == "scripted-test" and t["date"]


def test_vlm_claim_does_not_override_signals():
    agent, _, _ = make_agent([plan(("median", 1), reason="this is clearly much better"), {"stop": True}])
    res = agent.run("p1", lines())
    assert res.best.plan_name == "none"


def test_signal_coverage_rejects_text_erasing_binarisation():
    agent, _, _ = make_agent([plan(("otsu", 2)), {"stop": True}])
    res = agent.run("p1", lines())
    otsu = next(s for s in res.trajectory["steps"] if s.get("plan") == "otsu:2")
    assert otsu["signals"]["confidence"] > 0.9 and not otsu["accepted"]


def test_plan_longer_than_three_is_a_format_error_without_ocr():
    four = plan(("median", 1), ("gaussian", 1), ("clahe", 1), ("unsharp", 1))
    agent, model, engine = make_agent([four, plan(("resize", 2)), {"stop": True}])
    res = agent.run("p1", lines())
    err = res.trajectory["steps"][1]
    assert "at most 3" in err["error"] and engine.calls == 10
    assert "could not be used" in model.prompts[1]
    assert res.best.plan_name == "resize:2"


def test_too_many_format_errors_stops():
    agent, _, _ = make_agent(["not json", "still not", "nope"], max_format_errors=2)
    res = agent.run("p1", lines())
    assert res.trajectory["stop_reason"] == "format_errors" and res.best.plan_name == "none"


def test_patience_stops_after_non_improving_tries():
    agent, _, _ = make_agent([plan(("median", 1)), plan(("gaussian", 1)), plan(("resize", 2))], patience=2)
    res = agent.run("p1", lines())
    assert res.trajectory["stop_reason"] == "patience" and res.best.plan_name == "none"


def test_repeated_plan_costs_no_ocr():
    agent, _, engine = make_agent([plan(("median", 1)), plan(("median", 1))], patience=2)
    res = agent.run("p1", lines())
    assert engine.calls == 10 and res.trajectory["steps"][-1]["skipped"] == "already tried"


def test_budget_limits_plan_evaluations():
    replies = [plan(("median", 1)), plan(("resize", 2)), plan(("resize", 3)), plan(("clahe", 1))]
    agent, _, engine = make_agent(replies, max_evaluations=3, patience=5)
    res = agent.run("p1", lines(4))
    assert res.trajectory["stop_reason"] == "budget" and res.trajectory["evaluations"] == 3
    assert engine.calls == 12


def test_same_plan_applied_to_every_line_of_the_photo():
    agent, _, _ = make_agent([plan(("resize", 2)), {"stop": True}])
    res = agent.run("p1", lines(7))
    assert len(res.best.results) == 7 and {r.text for r in res.best.results} == {GOOD}


def test_prompt_contents_and_image_only_ablation():
    agent, model, _ = make_agent([{"stop": True}])
    agent.run("p1", lines())
    assert "at most 3 steps" in model.prompts[0] and "bg_normalize" in model.prompts[0]
    assert BAD in model.prompts[0]
    agent2, model2, _ = make_agent([{"stop": True}], include_ocr=False)
    agent2.run("p1", lines())
    assert BAD not in model2.prompts[0] and "(not shown)" in model2.prompts[0]


def test_agent_run_takes_images_only():
    import inspect
    assert list(inspect.signature(PreprocessAgent.run).parameters) == ["self", "photo_id", "images"]


def test_helpers():
    assert sample_indices(3, 6) == [0, 1, 2]
    assert sample_indices(11, 6) == [0, 2, 4, 6, 8, 10]
    png = stack_lines(lines(3))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert parse_json_reply('```json\n{"stop": true}\n```') == {"stop": True}
    assert parse_json_reply('Sure: {"plan": []} done') == {"plan": []}
    with pytest.raises(ValueError):
        parse_json_reply("no json")


def test_openai_compat_model_request_and_routing(monkeypatch):
    import io
    import json

    from preocragent.agent import models

    sent = {}

    def fake_urlopen(req, timeout):
        sent["url"], sent["auth"] = req.full_url, req.headers["Authorization"]
        sent["body"] = json.loads(req.data)
        reply = {"model": "upstream-v2", "choices": [{"message": {"content": '{"stop": true}'}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gw.example/v1/")
    monkeypatch.setattr(models.urllib.request, "urlopen", fake_urlopen)
    m = models.make_model("openai:vision-x")
    assert isinstance(m, models.OpenAICompatModel) and m.model_id == "vision-x"
    assert m.query("plan?", b"\x89PNG") == '{"stop": true}'
    assert sent["url"] == "https://gw.example/v1/chat/completions" and sent["auth"] == "Bearer k"
    content = sent["body"]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "plan?"}
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert sent["body"]["temperature"] == 0.0 and m.served == {"upstream-v2": 1} and m.n_calls == 1

    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(models.ModelError):
        models.make_model("openai:vision-x")


def test_reasoning_effort_reaches_request_and_config(monkeypatch, tmp_path):
    import io
    import json

    from preocragent.agent import models

    sent = {}

    def fake_urlopen(req, timeout):
        sent["body"] = json.loads(req.data)
        return io.BytesIO(json.dumps({"model": "m", "choices": [{"message": {"content": "{}"}}]}).encode())

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gw.example/v1")
    monkeypatch.setattr(models.urllib.request, "urlopen", fake_urlopen)
    models.make_model("openai:x").query("p", None)
    assert "reasoning" not in sent["body"]
    models.make_model("openai:x", reasoning_effort="none").query("p", None)
    assert sent["body"]["reasoning"] == {"effort": "none"}

    cfg_path = tmp_path / "a.yaml"
    cfg_path.write_text(CONFIG.read_text().replace("temperature: 0.0", "temperature: 0.0\n  reasoning_effort: none", 1))
    assert AgentConfig.load(cfg_path).reasoning_effort == "none"
    assert AgentConfig.load(CONFIG).reasoning_effort is None
