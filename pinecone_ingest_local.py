import os
import glob
from dotenv import load_dotenv
from fitz import open as open_pdf  # PyMuPDF
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer
from pinecone import Pinecone

# 1. ENVIRONMENT & CONFIGURATION SETUP
# Load variables from the local .env file
load_dotenv()

# Retrieve keys from environment
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME")
DATA_FOLDER = r"C:\Users\tus03886\Downloads\Drug project"

# Safety check to make sure variables loaded properly
if not PINECONE_API_KEY:
    raise ValueError("Error: PINECONE_API_KEY not found. Please check your .env file.")
if not INDEX_NAME:
    raise ValueError("Error: PINECONE_INDEX_NAME not found. Please check your .env file.")

print(f"Initializing Pinecone Client for index: '{INDEX_NAME}'...")
pc = Pinecone(api_key=PINECONE_API_KEY)
index = pc.Index(INDEX_NAME)

# Load the local model that matches your 1024-dimension index requirement
print("Loading 1024-dimension embedding model (bge-large-en-v1.5)...")
embedding_model = SentenceTransformer("BAAI/bge-large-en-v1.5")

# Split configuration: 500 characters per text block with 50 character overlap safety buffer
text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=500,
    chunk_overlap=50,
    length_function=len
)

# 2. EXTRACT & CHUNK TEXT FROM SOURCE PDFs
payloads = []
vector_count = 0

# Locate all PDF files in the target data folder
pdf_files = glob.glob(os.path.join(DATA_FOLDER, "*.pdf"))
if not pdf_files:
    print(f"Warning: No PDF files found in directory: {DATA_FOLDER}")
else:
    print(f"Found {len(pdf_files)} PDF files. Commencing text extraction...")

for file_path in pdf_files:
    file_name = os.path.basename(file_path)
    print(f"Processing document: {file_name}")
    
    try:
        with open_pdf(file_path) as doc:
            for page_num, page in enumerate(doc, start=1):
                page_text = page.get_text()
                
                # Filter out empty pages or pure scanned images without text layer
                if not page_text.strip():
                    continue  
                
                # Segment raw text into chunks
                chunks = text_splitter.split_text(page_text)
                
                for chunk_index, chunk in enumerate(chunks):
                    vector_count += 1
                    # Establish a clean, deterministic unique ID for tracing
                    unique_id = f"{file_name}_p{page_num}_c{chunk_index}"
                    
                    payloads.append({
                        "id": unique_id,
                        "text": chunk,
                        "metadata": {
                            "source": file_name,
                            "page": page_num,
                            "text": chunk  # Essential for text reconstruction on search retrieval
                        }
                    })
    except Exception as e:
        print(f"Skipped processing {file_name} due to error: {e}")

# 3. CONVERT TO VECTORS AND UPSERT TO PINECONE IN BATCHES
total_chunks = len(payloads)
print(f"\nExtraction finalized. Generated {total_chunks} total text chunks.")

if total_chunks > 0:
    print("Generating 1024-dimension vectors and streaming to Pinecone...")
    
    # Controlled batch size limits memory overhead and protects network connections
    BATCH_SIZE = 64  
    
    for i in range(0, total_chunks, BATCH_SIZE):
        batch = payloads[i:i + BATCH_SIZE]
        batch_texts = [item["text"] for item in batch]
        
        # Calculate mathematical embeddings
        embeddings = embedding_model.encode(
            batch_texts, 
            normalize_embeddings=True
        ).tolist()
        
        # Structure payload according to Pinecone's data specification schema
        vectors_to_upsert = []
        for target_item, embedding in zip(batch, embeddings):
            vectors_to_upsert.append({
                "id": target_item["id"],
                "values": embedding,
                "metadata": target_item["metadata"]
            })
        
        # Push vector block to index
        index.upsert(vectors=vectors_to_upsert)
        print(f"Successfully uploaded batch: vectors {i} through {i + len(batch)}")
        
    print("\nPipeline complete! All documents have been fully indexed and are ready to query.")
else:
    print("\nPipeline stopped: No valid text chunks were generated from the source directory.")