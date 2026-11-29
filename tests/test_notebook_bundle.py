from __future__ import annotations

from pathlib import Path
import pytest

from build_notebook_bundle import (
    build_bundle,
    collect_session_files,
    csv_to_markdown,
    split_by_word_budget,
)


def test_csv_to_markdown_escapes_pipes() -> None:
    raw = "segment,arpu,note\nPrepaid|High,45000,Promo *A*\n"
    md = csv_to_markdown(raw)
    assert "| segment | arpu | note |" in md
    assert "|---|---|---|" in md
    assert r"Prepaid\|High" in md


def test_split_by_word_budget_respects_ceiling() -> None:
    text = "\n".join(["alpha beta gamma delta epsilon"] * 12) + "\n"
    chunks = split_by_word_budget(text, max_words=15)
    assert len(chunks) == 4
    assert all(len(c.split()) <= 15 for c in chunks)


def test_session_isolation_blocks_other_chat_tags(tmp_path: Path) -> None:
    chat_a = tmp_path / "chat_aaaa1111"
    chat_b = tmp_path / "chat_bbbb2222"
    chat_a.mkdir()
    chat_b.mkdir()
    (chat_a / "netra.md").write_text("# Cohort A\n100 rows\n", encoding="utf-8")
    foreign = chat_b / "other.md"
    foreign.write_text("# Secret B\n", encoding="utf-8")

    with pytest.raises(PermissionError, match="Session isolation violation"):
        collect_session_files(
            outputs_root=tmp_path,
            session_tag="aaaa1111",
            extra_files=[foreign],
            allow_multi_session=False,
        )


def test_forbidden_files_and_spec_files_excluded(tmp_path: Path) -> None:
    chat_a = tmp_path / "chat_aaaa1111"
    chat_a.mkdir()
    (chat_a / "readout.md").write_text("Valid readout", encoding="utf-8")
    (chat_a / "plan.spec.md").write_text("Internal spec", encoding="utf-8")
    (chat_a / "session_state.json").write_text("{}", encoding="utf-8")

    files = collect_session_files(tmp_path, "aaaa1111", [])
    assert [f.name for f in files] == ["readout.md"]

    out_dir = tmp_path / "bundle_out"
    manifest = build_bundle(files, out_dir, bundle_name="cvm_test", session_tag="aaaa1111")
    assert manifest["input_count"] == 1
    assert (out_dir / "cvm_test.md").is_file()
