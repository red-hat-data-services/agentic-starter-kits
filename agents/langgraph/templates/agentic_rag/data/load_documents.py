"""
Script to load documents from text files into the agent's vector store.

If the collection is empty, documents are chunked, embedded via the
OpenAI-compatible embeddings endpoint (BASE_URL / EMBEDDING_MODEL), and
inserted into the configured vector store (VECTOR_STORE_PROVIDER:
pgvector or milvus). If the collection already has content, the script
exits unless --replace is passed, in which case it re-creates it.

The same logic runs automatically on agent startup when AUTO_SEED=true
(the default) and the collection is empty, so a deployment pointing at a
fresh database becomes usable without a manual seeding step.
"""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Allow running both as `python data/load_documents.py` from the kit root
# and as `python -m` from elsewhere.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agentic_rag.vector_store import get_vector_store  # noqa: E402

load_dotenv(verbose=True)


def chunk_documents(docs_to_load: str, chunk_size: int = 512, chunk_overlap: int = 128):
    """Load a text file and split it into filtered chunks."""
    print("Loading documents from directory...")
    loader = TextLoader(docs_to_load)
    documents = loader.load()

    print("\nSplitting documents into chunks...")
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    all_chunks = text_splitter.split_documents(documents)

    # Filter out chunks that are empty, just whitespace, or just separator lines
    chunks = []
    for doc in all_chunks:
        content = doc.page_content.strip()
        if content and not all(c in "=-_*#|\n\r\t " for c in content):
            chunks.append(content)
    print(f"Created {len(chunks)} chunks (filtered out empty/separator chunks)")
    return chunks


def seed_vector_store(docs_to_load: str | None = None, replace: bool = False) -> int:
    """Index documents into the configured vector store. Returns chunk count."""
    import os

    if not docs_to_load:
        docs_to_load = os.getenv("DOCS_TO_LOAD", "./data/sample_knowledge.txt")

    vector_store = get_vector_store()

    # Emptiness check. Neither PGVector nor Milvus implements VectorStore.get(),
    # so probe with a k=1 similarity search instead — backend-agnostic, and it
    # doubles as an early validation of the embeddings endpoint. Any failure
    # (collection missing, backend unreachable) is treated as "empty": seeding
    # then either succeeds or surfaces the real error from add_texts.
    has_existing = False
    try:
        has_existing = bool(vector_store.similarity_search(query="", k=1))
    except Exception:
        has_existing = False

    if has_existing and not replace:
        print(
            "Vector store already has documents; skipping seeding (pass --replace to re-create)"
        )
        return 0

    if has_existing and replace:
        print("Re-creating collection (--replace)...")
        try:
            vector_store.delete_collection()
            vector_store = get_vector_store()
        except Exception as exc:  # pragma: no cover - backend-specific
            print(f"delete_collection not supported ({exc}); adding anyway")

    chunks = chunk_documents(docs_to_load)
    if not chunks:
        print("No chunks to insert")
        return 0

    metadatas = [
        {"source": Path(docs_to_load).name, "chunk_index": i}
        for i in range(len(chunks))
    ]
    ids = vector_store.add_texts(texts=chunks, metadatas=metadatas)

    print(f"Done! {len(ids)} chunks inserted into the vector store")
    return len(ids)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--docs",
        default=None,
        help="Path to the text file to index (default: $DOCS_TO_LOAD or ./data/sample_knowledge.txt)",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Re-create the collection even if it already has documents",
    )
    args = parser.parse_args()
    seed_vector_store(docs_to_load=args.docs, replace=args.replace)


if __name__ == "__main__":
    main()
