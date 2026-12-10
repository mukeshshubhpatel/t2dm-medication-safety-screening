"""
Module 3: Create embeddings and upload to Pinecone
Requires Pinecone API key in .env file
"""

import os
from dotenv import load_dotenv
import pinecone
from langchain.embeddings import OpenAIEmbeddings
from langchain.vectorstores import Pinecone as LangchainPinecone
import json
from typing import List, Dict
import time

# Load environment variables
load_dotenv()

class PineconeEmbeddingManager:
    def __init__(self):
        """Initialize Pinecone connection"""
        self.api_key = os.getenv("PINECONE_API_KEY")
        self.environment = os.getenv("PINECONE_ENVIRONMENT")
        self.openai_api_key = os.getenv("OPENAI_API_KEY")
        
        if not self.api_key:
            raise ValueError("PINECONE_API_KEY not found in .env file")
        if not self.environment:
            raise ValueError("PINECONE_ENVIRONMENT not found in .env file")
        if not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY not found in .env file")
        
        # Initialize Pinecone
        pinecone.init(
            api_key=self.api_key,
            environment=self.environment
        )
        
        # Initialize embeddings
        self.embeddings = OpenAIEmbeddings(
            openai_api_key=self.openai_api_key,
            model="text-embedding-ada-002"
        )
        
        self.index_name = "t2dm-clinical-tool"
        
    def create_index(self, dimension: int = 1536):
        """Create Pinecone index if it doesn't exist"""
        existing_indexes = pinecone.list_indexes()
        
        if self.index_name not in existing_indexes:
            print(f"Creating index: {self.index_name}")
            pinecone.create_index(
                name=self.index_name,
                dimension=dimension,
                metric="cosine",
                metadata_config={
                    "indexed": ["source", "type", "drug_keywords", "adr_keywords"]
                }
            )
            # Wait for index to be ready
            while not pinecone.describe_index(self.index_name).status['ready']:
                time.sleep(1)
            print(f"Index {self.index_name} created successfully")
        else:
            print(f"Index {self.index_name} already exists")
    
    def upload_chunks(self, chunks: List[Dict], batch_size: int = 100):
        """Upload chunks to Pinecone vector database"""
        
        # Get existing index
        index = pinecone.Index(self.index_name)
        
        # Prepare vectors
        vectors = []
        total_chunks = len(chunks)
        
        print(f"Uploading {total_chunks} chunks to Pinecone...")
        
        for i, chunk in enumerate(chunks):
            # Create embedding for the chunk text
            embedding = self.embeddings.embed_query(chunk["text"])
            
            # Prepare metadata
            metadata = {
                "text": chunk["text"],
                "source": chunk["metadata"]["source"],
                "type": chunk["metadata"]["type"],
                "chunk_index": chunk["metadata"]["chunk_index"],
                "drug_keywords": ",".join(chunk["metadata"]["drug_keywords"]),
                "adr_keywords": ",".join(chunk["metadata"]["adr_keywords"])
            }
            
            vector = {
                "id": chunk["id"],
                "values": embedding,
                "metadata": metadata
            }
            
            vectors.append(vector)
            
            # Upload in batches
            if len(vectors) >= batch_size or i == total_chunks - 1:
                index.upsert(vectors=vectors)
                print(f"Uploaded batch of {len(vectors)} vectors ({i+1}/{total_chunks})")
                vectors = []
        
        # Verify upload
        stats = index.describe_index_stats()
        print(f"\nUpload complete! Total vectors in index: {stats['total_vector_count']}")
        
        return index
    
    def search_similar(self, query: str, top_k: int = 5, filter_dict: Dict = None):
        """Search for similar chunks in Pinecone"""
        index = pinecone.Index(self.index_name)
        
        # Create query embedding
        query_embedding = self.embeddings.embed_query(query)
        
        # Search
        results = index.query(
            vector=query_embedding,
            top_k=top_k,
            include_metadata=True,
            filter=filter_dict
        )
        
        return results
    
    def delete_index(self):
        """Delete the index (use with caution)"""
        print(f"Deleting index: {self.index_name}")
        pinecone.delete_index(self.index_name)
        print("Index deleted")

def main():
    """Main function to upload to Pinecone"""
    print("=" * 60)
    print("Pinecone Embedding Upload Module")
    print("=" * 60)
    
    # Load processed chunks
    with open("processed_chunks.json", 'r', encoding='utf-8') as f:
        chunks = json.load(f)
    
    if not chunks:
        print("ERROR: No processed chunks found!")
        print("Please run '2_process_documents.py' first")
        return
    
    print(f"Loaded {len(chunks)} chunks from processed_chunks.json")
    
    # Initialize Pinecone manager
    manager = PineconeEmbeddingManager()
    
    # Create index
    manager.create_index()
    
    # Upload chunks
    manager.upload_chunks(chunks)
    
    # Test search
    print("\n" + "=" * 60)
    print("Testing Search Functionality")
    print("=" * 60)
    
    test_queries = [
        "What are the side effects of metformin?",
        "How do I recognize hypoglycemia in a patient taking glipizide?",
        "What are the contraindications for metformin use?",
        "Patient reports nausea and diarrhea after starting diabetes medication"
    ]
    
    for query in test_queries:
        print(f"\nQuery: {query}")
        results = manager.search_similar(query, top_k=2)
        for i, match in enumerate(results['matches']):
            print(f"  Result {i+1}: {match['metadata']['source']} (Score: {match['score']:.3f})")
            print(f"    Preview: {match['metadata']['text'][:150]}...")
    
    print("\n" + "=" * 60)
    print("PINEOCNE UPLOAD COMPLETE!")
    print("=" * 60)
    print("\nNext step: Run '4_rag_engine.py' to set up the RAG system")

if __name__ == "__main__":
    main()