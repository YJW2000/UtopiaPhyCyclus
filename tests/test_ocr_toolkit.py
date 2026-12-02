"""The recognition broker must never resolve an instrument through another bank."""
import pytest

from services import ocr_toolkit as toolkit


def test_only_this_bank_has_drawing_assets():
    local_name, local_id, foreign_id = {
        "physics": ("电流表", "ammeter", "separatory-funnel"),
        "math": ("刻度尺", "ruler", "volumetric-flask"),
        "chemistry": ("容量瓶", "volumetric-flask", "micrometer"),
    }[toolkit.subject()]
    assert toolkit.bundle()["subject"] == toolkit.subject()
    assert "lab/" + local_id + "}" in toolkit.reference(local_name)
    assert not toolkit.reference(foreign_id)
    if toolkit.subject() == "physics":
        first = next(line for line in toolkit.reference("0.6 A 30格 电流表").splitlines() if "格，每格" in line)
        assert "a-0p6-30" in first and "0.02" in first
    elif toolkit.subject() == "chemistry":
        assert "{lab/separatory-funnel}" in toolkit.reference("萃取分液")
    else:
        assert not toolkit.bundle()["meters"] and not toolkit.bundle()["assemblies"]


def test_ordinary_image_never_opens_drawing_catalogue(monkeypatch):
    def unexpected():
        pytest.fail("普通截图无须加载仪器目录")

    monkeypatch.setattr(toolkit, "bundle", unexpected)
    assert toolkit.route_messages([], lambda _: "求函数的零点。") == "求函数的零点。"


@pytest.mark.parametrize("crop", [r"\UtopiaImageCrop[0.65]{1}{1,1,999,999}", "[[FIG:meter]]"])
def test_cross_bank_picture_preserves_original_crop(crop):
    foreign = "volumetric-flask" if toolkit.subject() == "math" else "not-in-this-project"
    paired = "[[INSTRUMENT:diagram]]" + crop + r"\begin{tikzpicture}\pic {lab/" + foreign + r"};\end{tikzpicture}[[/INSTRUMENT]]"
    calls = []

    def recognize(prompt):
        calls.append(prompt)
        return {"fragments": [{"latex": paired}]}

    result = toolkit.route_page("按原题识别", recognize)
    assert len(calls) == 2
    assert result["fragments"][0]["latex"] == "[[INSTRUMENT:unreproducible]]" + crop + "[[/INSTRUMENT]]"


def test_visible_instrument_caption_recovers_a_missing_drawing():
    name = {"physics": "电流表", "math": "刻度尺", "chemistry": "烧杯"}[toolkit.subject()]
    initial = "读出图中" + name + "的读数。"
    calls = []

    def recognize(prompt):
        calls.append(prompt)
        text = initial if len(calls) == 1 else "已按原图转写。"
        return {"fragments": [{"latex": text}]}

    result = toolkit.route_page("识别", recognize)
    assert len(calls) == 2 and "【本题仪器资料" in calls[1]
    assert result["fragments"][0]["latex"] == "已按原图转写。"
    assert toolkit.route_messages([], lambda _: name + "的用途是什么？") == name + "的用途是什么？"


def test_latin_id_in_an_english_caption_matches_at_word_boundaries():
    shape = {"physics": "ammeter", "math": "ruler", "chemistry": "beaker"}[toolkit.subject()]
    assert "lab/" + shape + "}" in toolkit.reference("Read the " + shape + " in the diagram.")


def test_unresolved_lookup_stops_before_saving():
    marker = "[[LAB_LOOKUP:刻度尺]]"
    messages = []
    with pytest.raises(ValueError, match="仍返回检索标记"):
        toolkit.route_messages(messages, lambda _: marker)
    assert len(messages) == 1


def test_invalid_page_response_goes_to_existing_schema_validator():
    assert toolkit.route_page("识别", lambda _: None) is None
    assert toolkit.route_page("识别", lambda _: {"fragments": None}) == {"fragments": None}
