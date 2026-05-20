"""
ingest.py
---------
Loads all knowledge base documents from /knowledge_base,
chunks them, embeds them using Anthropic embeddings via
LangChain, and stores them in a local ChromaDB vector store.

Run this script once before running agent.py.
Re-run if any knowledge base documents are updated.

Usage:
    python src/ingest.py
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from langchain_community.document_loaders import TextLoader
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_text_splitters import RecursiveCharacterTextSplitter

# ── Load environment variables ────────────────────────────────────────────────
load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not ANTHROPIC_API_KEY:
    print("ERROR: ANTHROPIC_API_KEY not found in .env file.")
    sys.exit(1)

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR        = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR   = BASE_DIR / "knowledge_base"
CHROMA_DIR      = BASE_DIR / "chroma_db"

# ── Settings ──────────────────────────────────────────────────────────────────
CHUNK_SIZE      = 500
CHUNK_OVERLAP   = 50
COLLECTION_NAME = "autovolt_kb"


def load_documents(knowledge_dir: Path) -> list:
    """
    Load all .txt files from the knowledge base directory.
    Returns a list of LangChain Document objects.
    """
    documents = []
    txt_files = list(knowledge_dir.glob("*.txt"))

    if not txt_files:
        print(f"ERROR: No .txt files found in {knowledge_dir}")
        sys.exit(1)

    print(f"\nFound {len(txt_files)} documents to ingest:")
    for file_path in txt_files:
        print(f"  - {file_path.name}")
        loader = TextLoader(str(file_path), encoding="utf-8")
        docs = loader.load()
        for doc in docs:
            doc.metadata["source"] = file_path.name
        documents.extend(docs)

    print(f"\nTotal documents loaded: {len(documents)}")
    return documents


def chunk_documents(documents: list) -> list:
    """
    Split documents into smaller chunks for embedding.
    Returns a list of chunked LangChain Document objects.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", " ", ""]
    )
    chunks = splitter.split_documents(documents)
    print(f"Total chunks created: {len(chunks)}")
    return chunks


def embed_and_store(chunks: list) -> Chroma:
    """
    Embed chunks using local HuggingFace sentence-transformer
    embeddings and store them in a local ChromaDB vector store.
    Returns the Chroma vectorstore object.
    """
    print("\nInitializing HuggingFace embeddings...")
    embeddings = HuggingFaceEmbeddings(
        model_name="sentence-transformers/all-MiniLM-L6-v2"
    )

    print(f"Storing embeddings in ChromaDB at: {CHROMA_DIR}")
    vectorstore = Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        collection_name=COLLECTION_NAME,
        persist_directory=str(CHROMA_DIR)
    )

    print(f"Successfully stored {len(chunks)} chunks in ChromaDB.")
    return vectorstore


def verify_retrieval(vectorstore: Chroma) -> None:
    """
    Run 3 test queries to verify retrieval is working correctly.
    Prints top result and similarity score for each query.
    """
    test_queries = [
        "fault code E204 cell imbalance",
        "extended warranty cost PowerCore 90",
        "PowerCore 60 cold weather range reduction"
    ]

    print("\n── Retrieval Verification ───────────────────────────────────────")
    for query in test_queries:
        print(f"\nQuery: '{query}'")
        results = vectorstore.similarity_search_with_score(query, k=1)
        if results:
            doc, score = results[0]
            print(f"  Top result source : {doc.metadata.get('source', 'unknown')}")
            print(f"  Similarity score  : {score:.4f}")
            print(f"  Preview           : {doc.page_content[:120].strip()}...")
        else:
            print("  WARNING: No results returned for this query.")
    print("\n── Verification complete ────────────────────────────────────────")


def main():
    print("=" * 60)
    print("AutoVolt Knowledge Base Ingestion")
    print("=" * 60)

    print("\n[1/4] Loading documents...")
    documents = load_documents(KNOWLEDGE_DIR)

    print("\n[2/4] Chunking documents...")
    chunks = chunk_documents(documents)

    print("\n[3/4] Embedding and storing in ChromaDB...")
    vectorstore = embed_and_store(chunks)

    print("\n[4/4] Verifying retrieval...")
    verify_retrieval(vectorstore)

    print("\n✓ Ingestion complete. ChromaDB is ready for agent.py.")
    print(f"  Vector store location: {CHROMA_DIR}")
    print("=" * 60)


if __name__ == "__main__":
    main()