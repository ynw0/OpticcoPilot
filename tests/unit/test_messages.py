from opticcopilot.core.messages import message_text


def test_message_text_formats_known_key() -> None:
    text = message_text("architect.explicit_form", form="cooke_triplet")

    assert "cooke_triplet" in text
    assert "lens form" in text


def test_message_text_unknown_key_falls_back_to_key() -> None:
    assert message_text("missing.key") == "missing.key"
