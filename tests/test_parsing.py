import pytest

from forge.parsing import close_truncated, extract_json, strip_think


def test_plain_object():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_fenced_with_prose():
    text = 'Sure! Here you go:\n```json\n{"q": "x", "n": [1, 2]}\n```\nLet me know.'
    assert extract_json(text) == {"q": "x", "n": [1, 2]}


def test_trailing_commas_and_python_literals():
    assert extract_json('{"a": [1, 2,], "ok": True, "x": None,}') == {"a": [1, 2], "ok": True, "x": None}


def test_think_block_removed():
    text = "<think>the user wants {\"wrong\": 1}</think>\n{\"right\": 2}"
    assert extract_json(text) == {"right": 2}


def test_unterminated_think():
    assert strip_think("answer <think> rambling forever") == "answer"


def test_truncated_object_is_closed():
    text = '{"cases": [{"q": "a", "facts": ["x", "y"]}, {"q": "b", "facts": ["z"'
    data = extract_json(text)
    assert data["cases"][0]["q"] == "a"
    assert data["cases"][1]["facts"] == ["z"]


def test_truncated_inside_string():
    assert close_truncated('{"a": "hel') == '{"a": "hel"}'


def test_dangling_key_dropped():
    assert extract_json('{"a": 1, "b"') == {"a": 1}


def test_array_top_level():
    assert extract_json("result: [1, 2, 3] done") == [1, 2, 3]


def test_braces_inside_strings():
    assert extract_json('{"s": "use {x} and ]"}') == {"s": "use {x} and ]"}


def test_garbage_raises():
    with pytest.raises(ValueError):
        extract_json("no json here at all")
