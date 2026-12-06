from __future__ import annotations

import hashlib

import pytest

from agent.modules import render_contract


SCENES = [
    {"time_s": 0, "visual": "A cobalt clock opens", "search_keyword": "blue clock"},
    {"time_s": 2.3, "visual": "A paper plane turns", "search_keyword": "paper plane"},
]


def test_scene_boundaries_are_quantized_to_exact_cfr_frames():
    plan = render_contract.build_scene_plan(SCENES, 6.0)
    assert plan["total_frames"] == 180
    assert plan["scenes"][0]["start_frame"] == 0
    assert plan["scenes"][0]["end_frame"] == 69
    assert plan["scenes"][1]["start_frame"] == 69
    assert plan["scenes"][1]["end_frame"] == 180
    assert plan["scenes"][1]["end_s"] == 6.0
    assert plan["contract_version"] == "shorts-render-v1"


def test_scene_content_and_timing_change_rendered_art(tmp_path):
    first_plan = render_contract.build_scene_plan(SCENES, 6.0)
    image_a = render_contract.render_scene_art(first_plan["scenes"][0], first_plan, tmp_path / "a.png")

    changed_visual = [dict(SCENES[0], visual="A scarlet clock closes"), SCENES[1]]
    changed_plan = render_contract.build_scene_plan(changed_visual, 6.0)
    image_b = render_contract.render_scene_art(changed_plan["scenes"][0], changed_plan, tmp_path / "b.png")

    changed_timing = [SCENES[0], dict(SCENES[1], time_s=2.7)]
    timing_plan = render_contract.build_scene_plan(changed_timing, 6.0)
    image_c = render_contract.render_scene_art(timing_plan["scenes"][0], timing_plan, tmp_path / "c.png")

    assert hashlib.sha256(image_a.read_bytes()).digest() != hashlib.sha256(image_b.read_bytes()).digest()
    assert hashlib.sha256(image_a.read_bytes()).digest() != hashlib.sha256(image_c.read_bytes()).digest()


def test_scene_keyword_changes_rendered_card_pixels(tmp_path):
    first = render_contract.build_scene_plan(SCENES, 6.0)
    second = render_contract.build_scene_plan(
        [dict(SCENES[0], search_keyword="red bicycle"), SCENES[1]], 6.0
    )
    a = render_contract.render_scene_art(first["scenes"][0], first, tmp_path / "first.png")
    b = render_contract.render_scene_art(second["scenes"][0], second, tmp_path / "second.png")
    assert hashlib.sha256(a.read_bytes()).digest() != hashlib.sha256(b.read_bytes()).digest()


@pytest.mark.parametrize(
    "scenes,duration,fragment",
    [
        ([], 6, "non-empty"),
        ([{"time_s": 1, "visual": "x", "search_keyword": "x"}], 6, "start at 0"),
        ([{"time_s": 0, "visual": "x", "search_keyword": "x"}, {"time_s": 0, "visual": "y", "search_keyword": "y"}], 6, "strictly increasing"),
        ([{"time_s": 0, "visual": "x", "search_keyword": "x"}, {"time_s": 7, "visual": "y", "search_keyword": "y"}], 6, "audio end"),
        ([{"time_s": True, "visual": "x", "search_keyword": "x"}], 6, "finite number"),
        ([{"time_s": 0, "visual": "", "search_keyword": "x"}], 6, "visual"),
        ([{"time_s": 0, "visual": "x", "search_keyword": ""}], 6, "search_keyword"),
    ],
)
def test_invalid_storyboard_fails_closed(scenes, duration, fragment):
    with pytest.raises(render_contract.RenderContractError, match=fragment):
        render_contract.build_scene_plan(scenes, duration)


def test_contract_rejects_duplicate_frame_boundaries_after_rounding():
    scenes = [
        {"time_s": 0, "visual": "first", "search_keyword": "first"},
        {"time_s": 0.001, "visual": "too soon", "search_keyword": "second"},
    ]
    with pytest.raises(render_contract.RenderContractError, match="same output frame"):
        render_contract.build_scene_plan(scenes, 5)


def test_missing_font_is_not_silently_substituted(tmp_path, monkeypatch):
    plan = render_contract.build_scene_plan(SCENES, 6.0)
    monkeypatch.setattr(render_contract, "FONT_PATH", tmp_path / "missing.ttf")
    with pytest.raises(FileNotFoundError, match="required renderer font"):
        render_contract.render_scene_art(plan["scenes"][0], plan, tmp_path / "scene.png")
