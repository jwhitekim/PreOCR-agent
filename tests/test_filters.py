import cv2
import numpy as np
import pytest

from preocragent.tools import filters
from preocragent.tools.filters import LEVELS, TOOLS, PlanError, Step, apply_plan, parse_plan


def text_line(h=48, w=400, angle=0.0, shadow=False):
    img = np.full((h, w), 230, np.uint8)
    cv2.putText(img, "Spatial filters 123", (8, 34), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 30, 2)
    if shadow:
        img = (img * np.linspace(0.4, 1.0, w)[None, :]).astype(np.uint8)
    if angle:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        img = cv2.warpAffine(img, m, (w, h), borderValue=230)
    return img


def test_catalog_has_expected_tools_and_no_dewarping():
    names = set(TOOLS)
    assert {"resize", "median", "unsharp", "clahe", "otsu", "adaptive",
            "morph_open", "bg_normalize", "deskew"} <= names
    assert not any("warp" in n for n in names)
    assert 10 <= len(names) <= 13


@pytest.mark.parametrize("name", sorted(TOOLS))
@pytest.mark.parametrize("level", LEVELS)
def test_every_tool_level_returns_gray_uint8(name, level):
    out, hist = apply_plan(text_line(), [Step(name, level)])
    assert out.dtype == np.uint8 and out.ndim == 2
    assert hist[0].params == TOOLS[name].levels[level - 1]


def test_levels_are_three_distinct_settings():
    for t in TOOLS.values():
        assert len(t.levels) == 3 and len({tuple(sorted(p.items())) for p in t.levels}) == 3


def test_invalid_level_and_tool_rejected():
    with pytest.raises(PlanError):
        TOOLS["median"].params(4)
    with pytest.raises(PlanError):
        apply_plan(text_line(), [Step("dewarp", 1)])


def test_color_input_converted_once():
    color = cv2.cvtColor(text_line(), cv2.COLOR_GRAY2BGR)
    out, _ = apply_plan(color, [Step("median", 1)])
    assert out.ndim == 2


def test_plan_applied_in_order_with_history():
    img = text_line()
    out, hist = apply_plan(img, [Step("resize", 2), Step("otsu", 2)])
    assert [(h.tool, h.level) for h in hist] == [("resize", 2), ("otsu", 2)]
    assert out.shape == (96, 800)
    assert set(np.unique(out)) <= {0, 255}
    # order matters: binarising first then resizing yields interpolated grey values
    swapped, _ = apply_plan(img, [Step("otsu", 2), Step("resize", 2)])
    assert not np.array_equal(out, swapped)


def test_agent_plan_longer_than_three_rejected_before_running():
    plan = [Step("median", 1)] * 4
    with pytest.raises(PlanError, match="at most 3"):
        apply_plan(text_line(), plan)


def test_fixed_baseline_plan_runs_without_step_limit():
    plan = [Step("resize", 2), Step("otsu", 2), Step("median", 1),
            Step("morph_open", 1), Step("deskew", 2)]
    out, hist = apply_plan(text_line(), plan, max_steps=None)
    assert len(hist) == 5 and out.dtype == np.uint8


def test_deskew_recovers_rotation():
    est = filters.estimate_skew(text_line(h=120, angle=3.0), max_angle=5.0)
    assert est == pytest.approx(-3.0, abs=1.0)


def test_bg_normalize_flattens_shadow():
    img = text_line(shadow=True)
    out = TOOLS["bg_normalize"].fn(img, **TOOLS["bg_normalize"].params(2))
    left, right = out[:, :20].mean(), out[:, -20:].mean()
    assert abs(left - right) < abs(img[:, :20].mean() - img[:, -20:].mean()) / 2


def test_parse_plan_forms():
    assert parse_plan("resize:2, median:1") == [Step("resize", 2), Step("median", 1)]
    assert parse_plan([{"tool": "clahe", "level": "3"}]) == [Step("clahe", 3)]
    assert parse_plan("") == []
    with pytest.raises(PlanError):
        parse_plan([{"tool": "clahe"}])
