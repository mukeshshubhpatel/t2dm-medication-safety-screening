"""
Module 2: Process and chunk documents for RAG
Run after downloading documents
"""

import os
from pathlib import Path
from typing import List, Dict
import re
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain.document_loaders import TextLoader
import json

class DocumentProcessor:
    def __init__(self, doc_directory: str = "documents"):
        self.doc_directory = Path(doc_directory)
        self.chunks = []
        
    def load_documents(self) -> List[Dict]:
        """Load all text documents from the documents folder"""
        documents = []
        
        for file_path in self.doc_directory.glob("*.txt"):
            print(f"Loading: {file_path.name}")
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                documents.append({
                    "content": content,
                    "source": file_path.name,
                    "type": self._categorize_document(file_path.name)
                })
        
        print(f"Loaded {len(documents)} documents")
        return documents
    
    def _categorize_document(self, filename: str) -> str:
        """Categorize document by type for metadata"""
        if "adr" in filename or "safety" in filename:
            return "adverse_drug_reactions"
        elif "t2dm" in filename:
            return "clinical_guidelines"
        elif "onboarding" in filename:
            return "clinical_protocols"
        else:
            return "general_knowledge"
    
    def chunk_documents(self, documents: List[Dict]) -> List[Dict]:
        """Split documents into semantic chunks"""
        
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,  # Characters per chunk
            chunk_overlap=200,  # Overlap between chunks
            separators=["\n\n", "\n", " ", ""],
            length_function=len
        )
        
        all_chunks = []
        
        for doc in documents:
            # Split content into chunks
            chunks = text_splitter.split_text(doc["content"])
            
            # Create chunk objects with metadata
            for i, chunk in enumerate(chunks):
                chunk_obj = {
                    "id": f"{doc['source']}_chunk_{i}",
                    "text": chunk,
                    "metadata": {
                        "source": doc["source"],
                        "type": doc["type"],
                        "chunk_index": i,
                        "drug_keywords": self._extract_drug_keywords(chunk),
                        "adr_keywords": self._extract_adr_keywords(chunk)
                    }
                }
                all_chunks.append(chunk_obj)
        
        self.chunks = all_chunks
        print(f"Created {len(all_chunks)} chunks from {len(documents)} documents")
        return all_chunks
    
    def _extract_drug_keywords(self, text: str) -> List[str]:
        """Extract drug names from text for better retrieval"""
        drug_list = [
            "metformin", "glipizide", "insulin", "glargine", "sitagliptin",
            "empagliflozin", "semaglutide", "liraglutide", "dapagliflozin",
            "canagliflozin", "tirzepatide", "glimepiride", "glyburide",
            "pioglitazone", "rosiglitazone", "acarbose", "miglitol"
        ]
        
        found_drugs = []
        text_lower = text.lower()
        for drug in drug_list:
            if drug in text_lower:
                found_drugs.append(drug)
        return found_drugs
    
    def _extract_adr_keywords(self, text: str) -> List[str]:
        """Extract adverse reaction keywords"""
        adr_list = [
            "hypoglycemia", "nausea", "diarrhea", "vomiting", "lactic acidosis",
            "weight gain", "pancreatitis", "ut", "uti", "infection", "headache",
            "dizziness", "fatigue", "rash", "allergic", "anaphylaxis", "liver",
            "kidney", "renal", "cardiac", "heart failure", "stroke"
        ]
        
        found_adrs = []
        text_lower = text.lower()
        for adr in adr_list:
            if adr in text_lower:
                found_adrs.append(adr)
        return found_adrs
    
    def save_chunks(self, output_file: str = "processed_chunks.json"):
        """Save chunks to JSON file for later use"""
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(self.chunks, f, indent=2, ensure_ascii=False)
        print(f"Saved chunks to {output_file}")
    
    def load_chunks(self, input_file: str = "processed_chunks.json") -> List[Dict]:
        """Load chunks from JSON file"""
        with open(input_file, 'r', encoding='utf-8') as f:
            self.chunks = json.load(f)
        print(f"Loaded {len(self.chunks)} chunks from {input_file}")
        return self.chunks

def main():
    """Main processing function"""
    print("=" * 60)
    print("Document Processing Module")
    print("=" * 60)
    
    processor = DocumentProcessor()
    
    # Load documents
    documents = processor.load_documents()
    
    if not documents:
        print("\nERROR: No documents found!")
        print("Please run '1_download_documents.py' first")
        return
    
    # Chunk documents
    chunks = processor.chunk_documents(documents)
    
    # Save chunks
    processor.save_chunks()
    
    # Print statistics
    print("\n" + "=" * 60)
    print("PROCESSING SUMMARY")
    print("=" * 60)
    print(f"Documents processed: {len(documents)}")
    print(f"Chunks created: {len(chunks)}")
    print(f"Average chunk size: {sum(len(c['text']) for c in chunks)/len(chunks):.0f} characters")
    
    print("\nNext step: Run '3_create_embeddings.py' to upload to Pinecone")

if __name__ == "__main__":
    main()