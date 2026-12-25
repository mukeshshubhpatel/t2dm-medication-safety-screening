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
    source, chunk_index, total_chunks, doc_hash

Usage, from the project folder:
    python 2_build_knowledge_base.py "C:/path/to/folder"                 # dry run: report only
    python 2_build_knowledge_base.py "C:/path/to/folder" --upload        # write to Pinecone
    python 2_build_knowledge_base.py --delete "some file.pdf"           # remove one document

Options:
    --namespace NAME   target namespace (default: PINECONE_NAMESPACE from .env)
    --upload           write new or changed documents; without it nothing is sent
    --force            with --upload, re-upload documents even if unchanged
    --tag-existing     fingerprint chunks uploaded before fingerprints existed
    --chunk-size N     characters per chunk (default 1000)
    --overlap N        characters shared by neighbouring chunks (default 150)

Duplicates are never uploaded. Every chunk carries `doc_hash`, a fingerprint of
its document's extracted text. Before writing a document the script asks the
index whether that fingerprint is already stored:
    stored under another name  -> skipped (a copy, e.g. "x (1).pdf" or a re-download)
    stored under the same name -> skipped as unchanged (use --force to re-upload)
    not stored                 -> the name's old chunks are deleted, new ones written
Within one folder, files with the same text are also indexed only once.

Needs PINECONE_API_KEY and PINECONE_INDEX_NAME in .env, and PyMuPDF for PDFs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

BATCH = 96  # Pinecone's limit for records embedded by the index per upsert
SEPARATORS = ["\n\n", "\n", ". ", " ", ""]
COPY_NAME = re.compile(r"(\s\(\d+\)|\s-\s?copy(\s\(\d+\))?|\scopy(\s\d+)?)$", re.IGNORECASE)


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


@dataclass
class Doc:
    name: str
    chunks: list[str]
    doc_hash: str  # SHA-256 of the extracted text: the document's fingerprint


def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).lower().encode("utf-8")).hexdigest()


def collect(folder: Path, size: int, overlap: int) -> tuple[list[Doc], list[str]]:
    """Returns ([Doc], [skipped-file notes]). Files whose text matches an earlier file are skipped."""
    # Originals before copies such as "x (1).pdf" or "x - Copy.pdf", so a duplicate keeps the original name.
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".txt")),
                   key=lambda p: (bool(COPY_NAME.search(p.stem)), p.name.lower()))
    seen: dict[str, str] = {}
    out, skipped = [], []
    for path in files:
        try:
            text = clean(read_file(path))
        except Exception as exc:
            skipped.append(f"{path.name}: could not read ({exc})")
            continue
        if len(text) < 50:
            skipped.append(f"{path.name}: no text layer (scanned image?)")
            continue
        digest = text_hash(text)
        if digest in seen:
            skipped.append(f"{path.name}: same content as {seen[digest]}")
            continue
        seen[digest] = path.name
        out.append(Doc(path.name, split_text(text, size, overlap), digest))
    return out, skipped


def records_for(doc: Doc) -> list[dict]:
    return [{"_id": f"{doc.name}_{i}", "text": c, "source": doc.name, "chunk_index": i,
             "total_chunks": len(doc.chunks), "doc_hash": doc.doc_hash}
            for i, c in enumerate(doc.chunks)]


# ── Pinecone ────────────────────────────────────────────────────────────────────

def open_index():
    from dotenv import load_dotenv
    from pinecone import Pinecone

    load_dotenv(Path(__file__).with_name(".env"))
    key, name = os.getenv("PINECONE_API_KEY"), os.getenv("PINECONE_INDEX_NAME")
    if not key or not name:
        sys.exit("PINECONE_API_KEY and PINECONE_INDEX_NAME must be set in .env")
    pc = Pinecone(api_key=key)
    desc = pc.describe_index(name)
    if not getattr(desc, "embed", None):
        sys.exit(f"Index '{name}' has no integrated embedding model; this script needs one.")
    return pc.Index(name), desc.dimension


def chunk_ids(index, namespace: str, doc_name: str) -> list[str]:
    """IDs of every chunk stored for one document name."""
    return [i for page in index.list(prefix=f"{doc_name}_", namespace=namespace) for i in page
            if re.fullmatch(re.escape(doc_name) + r"_\d+", i)]


def indexed_as(index, namespace: str, dim: int, doc_hash: str) -> str | None:
    """Name under which a document with this fingerprint is already stored, if any.
    A metadata-filtered query with a placeholder vector: no embedding is used."""
    probe = [0.0] * dim
    probe[0] = 1.0
    res = index.query(vector=probe, top_k=1, namespace=namespace, include_metadata=True,
                      filter={"doc_hash": {"$eq": doc_hash}})
    return res.matches[0].metadata.get("source") if res.matches else None


def upload(docs: list[Doc], namespace: str, force: bool = False) -> None:
    """Upload each document unless its content is already in the index (under any name)."""
    index, dim = open_index()
    added = 0
    for doc in docs:
        existing = indexed_as(index, namespace, dim, doc.doc_hash)
        if existing and existing != doc.name:
            print(f"  skipped        {doc.name}: same content already indexed as {existing}")
            continue
        if existing == doc.name and not force:
            print(f"  unchanged      {doc.name}")
            continue
        old = chunk_ids(index, namespace, doc.name)
        for i in range(0, len(old), 1000):
            index.delete(ids=old[i:i + 1000], namespace=namespace)
        recs = records_for(doc)
        for i in range(0, len(recs), BATCH):
            index.upsert_records(namespace, recs[i:i + BATCH])
        added += 1
        print(f"  uploaded {len(recs):4d}  {doc.name}" + (f"  (replaced {len(old)} old chunks)" if old else ""))
    print(f"{added} document(s) written.")


def tag_existing(docs: list[Doc], namespace: str) -> None:
    """Add the fingerprint to chunks uploaded before fingerprints existed, so later
    uploads can recognise their content. Only metadata changes; nothing is re-embedded."""
    from concurrent.futures import ThreadPoolExecutor

    index, _ = open_index()
    for doc in docs:
        ids = chunk_ids(index, namespace, doc.name)
        if not ids:
            print(f"  not in index   {doc.name}")
            continue
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i: index.update(id=i, set_metadata={"doc_hash": doc.doc_hash},
                                                 namespace=namespace), ids))
        print(f"  tagged {len(ids):4d}  {doc.name}")


def delete_document(doc_name: str, namespace: str) -> None:
    index, _ = open_index()
    ids = chunk_ids(index, namespace, doc_name)
    for i in range(0, len(ids), 1000):
        index.delete(ids=ids[i:i + 1000], namespace=namespace)
    print(f"Deleted {len(ids)} chunks of '{doc_name}' from namespace '{namespace}'.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, nargs="?", help="folder of PDF / .txt source documents")
    ap.add_argument("--namespace", default=None)
    ap.add_argument("--upload", action="store_true", help="write new or changed documents to Pinecone")
    ap.add_argument("--force", action="store_true", help="with --upload: re-upload documents that are unchanged")
    ap.add_argument("--tag-existing", action="store_true",
                    help="add fingerprints to chunks uploaded before fingerprints existed (metadata only)")
    ap.add_argument("--delete", metavar="FILE_NAME", help="delete one document's chunks from the index")
    ap.add_argument("--chunk-size", type=int, default=1000)
    ap.add_argument("--overlap", type=int, default=150)
    args = ap.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
    namespace = args.namespace or os.getenv("PINECONE_NAMESPACE") or ""

    if args.delete:
        delete_document(args.delete, namespace)
        return
    if args.folder is None or not args.folder.is_dir():
        sys.exit("Give a folder of source documents (or --delete FILE_NAME).")
    docs, skipped = collect(args.folder, args.chunk_size, args.overlap)
    total = sum(len(d.chunks) for d in docs)

    print(f"{len(docs)} documents, {total} chunks (chunk size {args.chunk_size}, overlap {args.overlap})")
    for d in docs:
        print(f"  {len(d.chunks):4d}  {d.name}")
    for note in skipped:
        print(f"  skipped  {note}")

    if args.tag_existing:
        print(f"\nTagging existing chunks in namespace '{namespace}'...")
        tag_existing(docs, namespace)
    elif args.upload:
        print(f"\nUploading to namespace '{namespace}'...")
        upload(docs, namespace, force=args.force)
        print("New records can take a few seconds to become searchable.")
    else:
        print("\nDry run: nothing was sent to Pinecone. Add --upload to write.")


if __name__ == "__main__":
    main()
