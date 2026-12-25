"""Split policy markdown files into one chunk per numbered clause.

Each chunk keeps the policy title and section title in its text, so a chunk
still makes sense when it is shown on its own.
"""
import json
import re
import sys
from pathlib import Path

SECTION = re.compile(r"^## (\d+)\.\s+(.+)$")
CLAUSE = re.compile(r"^(\d+\.\d+)\s+(.+)$")


def chunk_policy(path: str | Path) -> list[dict[str, str]]:
    path = Path(path)
    doc_id = path.stem.replace("_policy", "")
    policy_title = ""
    section_number = section_title = ""
    clauses: list[tuple[str, str, str, list[str]]] = []

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# ") and not policy_title:
            policy_title = line[2:].strip()
            continue
        m = SECTION.match(line)
        if m:
            section_number, section_title = m.group(1), m.group(2).strip()
            continue
        m = CLAUSE.match(line)
        if m and section_number:
            clauses.append((m.group(1), section_number, section_title, [m.group(2)]))
            continue
        if clauses:  # continuation line of the previous clause
            clauses[-1][3].append(line)

    chunks = []
    for clause_number, sec_num, sec_title, lines in clauses:
        body = " ".join(lines)
        chunks.append(
            {
                "id": f"{doc_id}_{clause_number.replace('.', '_')}",
                "doc_id": doc_id,
                "policy_title": policy_title,
                "section_number": sec_num,
                "section_title": sec_title,
                "clause_number": clause_number,
                "content": f"{policy_title} | {sec_title} {clause_number}: {body}",
            }
        )
    return chunks


def chunk_folder(folder: str | Path) -> list[dict[str, str]]:
    chunks: list[dict[str, str]] = []
    for p in sorted(Path(folder).glob("*_policy.md")):
        chunks.extend(chunk_policy(p))
    return chunks


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "docs"
    out = chunk_folder(folder)
    Path("data/chunks.jsonl").write_text(
        "\n".join(json.dumps(c) for c in out) + "\n", encoding="utf-8"
    )
    print(f"{len(out)} chunks written to data/chunks.jsonl")
