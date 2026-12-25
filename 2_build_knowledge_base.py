"""
Build (or rebuild) the RAG knowledge base in Pinecone.

Reads every PDF and .txt file in a folder, splits the text into overlapping
chunks and upserts them as records into the Pinecone index the apps query.
The index embeds the text itself (integrated embedding, llama-text-embed-v2),
so no embedding model or OpenAI key is needed here, and documents and queries
are always embedded by the same model.

Record format (matches the live index, so re-running updates in place):
    id        "<file name>_<chunk number>"
    text      the chunk (the field the index embeds)
    source, chunk_index, total_chunks

Usage, from the project folder:
    python 2_build_knowledge_base.py "C:/path/to/Drug data"            # dry run: report only
    python 2_build_knowledge_base.py "C:/path/to/Drug data" --upload   # write to Pinecone

Options:
    --namespace NAME   target namespace (default: PINECONE_NAMESPACE from .env)
    --upload           actually write; without it nothing is sent to Pinecone
    --chunk-size N     characters per chunk (default 1000)
    --overlap N        characters shared by neighbouring chunks (default 150)

Identical files (same content, different name, e.g. "x.pdf" and "x (1).pdf") are
indexed once. Before a file is uploaded its old chunks are deleted, so a file
that now yields fewer chunks leaves no stale ones behind.

Needs PINECONE_API_KEY and PINECONE_INDEX_NAME in .env, and PyMuPDF for PDFs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

BATCH = 96  # Pinecone's limit for records embedded by the index per upsert
SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def read_file(path: Path) -> str:
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8", errors="replace")
    import fitz  # PyMuPDF

    with fitz.open(path) as doc:
        return "\n\n".join(page.get_text() for page in doc)


def clean(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"-\n(?=[a-z])", "", text)    # re-join words hyphenated across lines
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Recursive splitter: break on paragraphs, then lines, sentences, words,
    so chunks end at natural boundaries; neighbouring chunks share `overlap` chars."""
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")

    def pieces(t: str, seps: list[str]) -> list[str]:
        if len(t) <= size:
            return [t]
        sep, rest = seps[0], seps[1:]
        parts = t.split(sep) if sep else list(t)
        out: list[str] = []
        for i, p in enumerate(parts):
            p = p + sep if sep and i < len(parts) - 1 else p
            out.extend(pieces(p, rest) if len(p) > size and rest else [p])
        return out

    chunks: list[str] = []
    current = ""
    for p in pieces(text, SEPARATORS):
        if current and len(current) + len(p) > size:
            chunks.append(current.strip())
            room = min(overlap, size - len(p))   # the overlap must not push the chunk past `size`
            tail = current[-room:] if room > 0 else ""
            cut = tail.find(" ")                 # start the overlap on a word boundary
            current = (tail[cut + 1:] if cut != -1 else "") + p
        else:
            current += p
    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if c]


def collect(folder: Path, size: int, overlap: int) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """Returns ([(file name, chunks)], [skipped-file notes])."""
    # Originals before browser copies such as "x (1).pdf", so a duplicate keeps the original name.
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".txt")),
                   key=lambda p: (bool(re.search(r" \(\d+\)$", p.stem)), p.name.lower()))
    seen: dict[str, str] = {}
    out, skipped = [], []
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            skipped.append(f"{path.name}: same content as {seen[digest]}")
            continue
        seen[digest] = path.name
        try:
            text = clean(read_file(path))
        except Exception as exc:
            skipped.append(f"{path.name}: could not read ({exc})")
            continue
        if len(text) < 50:
            skipped.append(f"{path.name}: no text layer (scanned image?)")
            continue
        out.append((path.name, split_text(text, size, overlap)))
    return out, skipped


def records_for(name: str, chunks: list[str]) -> list[dict]:
    return [{"_id": f"{name}_{i}", "text": c, "source": name, "chunk_index": i, "total_chunks": len(chunks)}
            for i, c in enumerate(chunks)]


def upload(docs: list[tuple[str, list[str]]], namespace: str) -> None:
    from dotenv import load_dotenv
    from pinecone import Pinecone

    load_dotenv(Path(__file__).with_name(".env"))
    key, name = os.getenv("PINECONE_API_KEY"), os.getenv("PINECONE_INDEX_NAME")
    if not key or not name:
        sys.exit("PINECONE_API_KEY and PINECONE_INDEX_NAME must be set in .env")
    pc = Pinecone(api_key=key)
    if not getattr(pc.describe_index(name), "embed", None):
        sys.exit(f"Index '{name}' has no integrated embedding model; this script needs one.")
    index = pc.Index(name)

    for doc_name, chunks in docs:
        old = [i for page in index.list(prefix=f"{doc_name}_", namespace=namespace) for i in page
               if re.fullmatch(re.escape(doc_name) + r"_\d+", i)]
        for i in range(0, len(old), 1000):
            index.delete(ids=old[i:i + 1000], namespace=namespace)
        recs = records_for(doc_name, chunks)
        for i in range(0, len(recs), BATCH):
            index.upsert_records(namespace, recs[i:i + BATCH])
        print(f"  uploaded {len(recs):4d} chunks  {doc_name}" + (f"  (replaced {len(old)})" if old else ""))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="folder of PDF / .txt source documents")
    ap.add_argument("--namespace", default=None)
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--chunk-size", type=int, default=1000)
    ap.add_argument("--overlap", type=int, default=150)
    args = ap.parse_args(argv)

    if not args.folder.is_dir():
        sys.exit(f"Not a folder: {args.folder}")
    docs, skipped = collect(args.folder, args.chunk_size, args.overlap)
    total = sum(len(c) for _, c in docs)

    print(f"{len(docs)} documents, {total} chunks (chunk size {args.chunk_size}, overlap {args.overlap})")
    for name, chunks in docs:
        print(f"  {len(chunks):4d}  {name}")
    for note in skipped:
        print(f"  skipped  {note}")

    if not args.upload:
        print("\nDry run: nothing was sent to Pinecone. Add --upload to write.")
        return
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
    namespace = args.namespace or os.getenv("PINECONE_NAMESPACE") or ""
    print(f"\nUploading to namespace '{namespace}'...")
    upload(docs, namespace)
    print("Done. New records can take a few seconds to become searchable.")


if __name__ == "__main__":
    main()
