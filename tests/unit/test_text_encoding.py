from opticcopilot.core.text_encoding import repair_mojibake_text, repair_text_tree


def test_repair_utf8_as_latin1_chinese_text() -> None:
    mojibake = "è§åºï¼42.00 (åº¦) å­å"

    repaired = repair_mojibake_text(mojibake)

    assert repaired == "视场：42.00 (度) 子午"


def test_repair_text_tree_preserves_clean_values() -> None:
    value = {
        "source": "Zemax OpticStudio",
        "content": "ç°ä»£åå­¦è®¾è®¡",
        "numbers": [1, 2, 3],
    }

    repaired = repair_text_tree(value)

    assert repaired["source"] == "Zemax OpticStudio"
    assert repaired["content"] == "现代光学设计"
    assert repaired["numbers"] == [1, 2, 3]
