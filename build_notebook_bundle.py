#!/usr/bin/env python3
"""Compile session-isolated Netra/Search outputs into Gemini Notebook Enterprise bundles."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

PROJECT_NUMBER = "195467123768"
LOCATION = "global"
DEFAULT_MAX_WORDS = 450_000  # Safe buffer under Google's 500,000-word per-source limit
ALLOWED_EXTENSIONS = {".md", ".txt", ".csv"}
FORBIDDEN_FILENAMES = {"agentspace_xsrf.json", "session_state.json", ".env"}


def csv_to_markdown(csv_text: str, max_rows: int = 2000) -> str:
    """Convert CSV content into a clean Markdown table so Notebook avoids XLSX/CSV parser quirks."""
    reader = list(csv.reader(io.StringIO(csv_text)))
    if not reader:
        return "_Empty CSV source._\n"
    header = [cell.strip().replace("|", r"\|") for cell in reader[0]]
    body = reader[1 : max_rows + 1]
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join(["---"] * len(header)) + "|",
    ]
    for row in body:
        padded = (row + [""] * len(header))[: len(header)]
        escaped = [cell.strip().replace("|", r"\|").replace("\n", " ") for cell in padded]
        lines.append("| " + " | ".join(escaped) + " |")
    if len(reader) - 1 > max_rows:
        lines.append(f"\n> Truncated {len(reader) - 1 - max_rows} rows (exceeded max_rows={max_rows}).")
    return "\n".join(lines) + "\n"


def split_by_word_budget(text: str, max_words: int = DEFAULT_MAX_WORDS) -> list[str]:
    """Split text on line boundaries while strictly enforcing <= max_words per chunk."""
    if max_words <= 0:
        raise ValueError("max_words must be positive")
    chunks: list[str] = []
    current_lines: list[str] = []
    current_words = 0

    for line in text.splitlines(keepends=True):
        line_words = len(line.split())
        if line_words > max_words:
            if current_lines:
                chunks.append("".join(current_lines))
                current_lines, current_words = [], 0
            words = line.split()
            for idx in range(0, len(words), max_words):
                chunks.append(" ".join(words[idx : idx + max_words]) + "\n")
            continue
        if current_words + line_words > max_words and current_lines:
            chunks.append("".join(current_lines))
            current_lines, current_words = [line], line_words
        else:
            current_lines.append(line)
            current_words += line_words

    if current_lines:
        chunks.append("".join(current_lines))
    return chunks or [""]


def collect_session_files(
    outputs_root: Path,
    session_tag: str | None,
    extra_files: list[Path],
    allow_multi_session: bool = False,
) -> list[Path]:
    """Collect allowed source files while enforcing single-session isolation by default."""
    collected: list[Path] = []
    if session_tag:
        session_dir = outputs_root / f"chat_{session_tag}"
        if not session_dir.is_dir():
            raise FileNotFoundError(f"Session directory not found: {session_dir}")
        for path in sorted(session_dir.rglob("*")):
            if (
                path.is_file()
                and path.name not in FORBIDDEN_FILENAMES
                and not path.name.endswith(".spec.md")
                and path.suffix.lower() in ALLOWED_EXTENSIONS
            ):
                collected.append(path)

    for raw_path in extra_files:
        resolved = raw_path.resolve()
        if resolved.name in FORBIDDEN_FILENAMES:
            raise ValueError(f"Refusing to bundle sensitive/state file: {resolved.name}")
        if session_tag and not allow_multi_session:
            for parent in resolved.parents:
                if parent.name.startswith("chat_") and parent.name != f"chat_{session_tag}":
                    raise PermissionError(
                        f"Session isolation violation: {resolved} belongs to {parent.name}, "
                        f"expected chat_{session_tag}. Pass --allow-multi-session to override."
                    )
        if resolved.suffix.lower() not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file extension {resolved.suffix} for {resolved}")
        collected.append(resolved)

    deduped: list[Path] = []
    seen: set[Path] = set()
    for p in collected:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            deduped.append(p)
    return deduped


def build_bundle(
    sources: list[Path],
    out_dir: Path,
    bundle_name: str,
    session_tag: str | None = None,
    max_words: int = DEFAULT_MAX_WORDS,
) -> dict[str, object]:
    """Render provenance-stamped Markdown source files and a manifest.json."""
    if not sources:
        raise ValueError("No eligible .md, .txt, or .csv files found to bundle.")
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    sections: list[str] = [
        f"# Gemini Notebook Bundle: {bundle_name}\n\n"
        f"- **Generated UTC:** `{ts}`\n"
        f"- **Session Tag:** `{session_tag or 'manual'}`\n"
        f"- **Source File Count:** `{len(sources)}`\n\n---\n\n"
    ]

    for src in sources:
        raw = src.read_text(encoding="utf-8", errors="replace")
        body = csv_to_markdown(raw) if src.suffix.lower() == ".csv" else raw
        sections.append(f"## Source: `{src.name}`\n\n{body.strip()}\n\n---\n\n")

    combined = "".join(sections)
    chunks = split_by_word_budget(combined, max_words=max_words)
    written_files: list[str] = []

    for idx, chunk in enumerate(chunks, start=1):
        suffix = f"_part{idx:02d}" if len(chunks) > 1 else ""
        target = out_dir / f"{bundle_name}{suffix}.md"
        target.write_text(chunk, encoding="utf-8")
        written_files.append(str(target))

    manifest = {
        "bundle_name": bundle_name,
        "generated_utc": ts,
        "session_tag": session_tag,
        "input_count": len(sources),
        "output_files": written_files,
        "total_words": len(combined.split()),
        "max_words_per_file": max_words,
    }
    (out_dir / f"{bundle_name}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return manifest


def probe_notebook_api(project_number: str = PROJECT_NUMBER, location: str = LOCATION) -> int:
    """Read-only check testing whether gcloud user credentials have Cloud NotebookLM User IAM."""
    gcloud_bin = shutil.which("gcloud") or shutil.which("gcloud.cmd")
    if not gcloud_bin:
        print(json.dumps({"ok": False, "reason": "gcloud_cli_not_installed"}))
        return 1

    proc = subprocess.run(
        [gcloud_bin, "auth", "print-access-token"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    token = proc.stdout.strip()
    if proc.returncode != 0 or not token:
        print(json.dumps({"ok": False, "reason": "no_active_gcloud_token"}))
        return 1

    url = (
        f"https://{location}-discoveryengine.googleapis.com/v1alpha/"
        f"projects/{project_number}/locations/{location}/notebooks:listRecentlyViewed?pageSize=1"
    )
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
            count = len(payload.get("notebooks", []))
            print(json.dumps({"ok": True, "status": resp.status, "visible_notebooks": count}))
            return 0
    except urllib.error.HTTPError as exc:
        print(json.dumps({"ok": False, "status": exc.code, "reason": exc.reason}))
        return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-tag", help="8-char Antigravity conversation tag")
    parser.add_argument("--bundle-name", default="ioh_notebook_bundle", help="Output bundle slug")
    parser.add_argument("-f", "--file", action="append", default=[], help="Extra .md/.txt/.csv file")
    parser.add_argument("--outputs-root", default="outputs", help="Root outputs directory")
    parser.add_argument("--out-dir", default="", help="Target directory (defaults to outputs/notebook_bundles/<bundle_name>)")
    parser.add_argument("--max-words", type=int, default=DEFAULT_MAX_WORDS)
    parser.add_argument("--allow-multi-session", action="store_true")
    parser.add_argument("--probe-notebook-api", action="store_true", help="Run read-only v1alpha IAM probe")
    args = parser.parse_args(argv)

    if args.probe_notebook_api:
        return probe_notebook_api()

    if not args.session_tag and not args.file:
        parser.error("Provide --session-tag and/or at least one -f/--file, or --probe-notebook-api.")

    outputs_root = Path(args.outputs_root)
    extra_paths = [Path(p) for p in args.file]
    sources = collect_session_files(
        outputs_root=outputs_root,
        session_tag=args.session_tag,
        extra_files=extra_paths,
        allow_multi_session=args.allow_multi_session,
    )
    target_dir = (
        Path(args.out_dir)
        if args.out_dir
        else outputs_root / "notebook_bundles" / args.bundle_name
    )
    manifest = build_bundle(
        sources=sources,
        out_dir=target_dir,
        bundle_name=args.bundle_name,
        session_tag=args.session_tag,
        max_words=args.max_words,
    )
    print(json.dumps(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
