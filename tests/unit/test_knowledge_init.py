"""Tests for knowledge package initialization."""


def test_knowledge_package_imports():
    """Verify knowledge package can be imported."""
    from opticcopilot import knowledge

    assert hasattr(knowledge, "ChromaKnowledgeStore")
    assert hasattr(knowledge, "__version__")


def test_chroma_knowledge_store_exists():
    """Verify ChromaKnowledgeStore is importable."""
    from opticcopilot.knowledge import ChromaKnowledgeStore
    assert ChromaKnowledgeStore is not None


def test_knowledge_version():
    """Verify knowledge package has a version."""
    from opticcopilot import knowledge
    assert knowledge.__version__ == "0.2.0"
