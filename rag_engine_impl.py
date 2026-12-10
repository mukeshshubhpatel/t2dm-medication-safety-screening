"""
Module 4: RAG Engine for T2DM medication safety analysis.

Default generation provider is local Ollama.
Default retrieval embedding provider is Pinecone Inference to match Pinecone index dimensions.

Environment variables:
- LLM_PROVIDER (optional, default: ollama; options: ollama, openai, gemini)
- GEMINI_API_KEY, GEMINI_CHAT_MODEL (default gemini-2.5-flash) when LLM_PROVIDER=gemini
- EMBEDDING_PROVIDER (optional, default: pinecone; options: pinecone, ollama, openai)

Ollama:
- OLLAMA_BASE_URL (optional, default: http://localhost:11434)
- OLLAMA_CHAT_MODEL (optional, default: qwen2.5:3b)
- OLLAMA_EMBED_MODEL (optional, default: nomic-embed-text)

OpenAI (optional fallback):
- OPENAI_API_KEY
- OPENAI_EMBEDDING_MODEL (optional, default: text-embedding-3-small)
- OPENAI_CHAT_MODEL (optional, default: gpt-4o-mini)

Pinecone:
- PINECONE_API_KEY
- PINECONE_INDEX_NAME
- PINECONE_NAMESPACE (optional)
- PINECONE_TOP_K (optional, default: 5)
- PINECONE_EMBED_MODEL (optional, default: llama-text-embed-v2)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests
from dotenv import load_dotenv
from pinecone import Pinecone


@dataclass
class RetrievedChunk:
    id: str
    score: float
    text: str
    source: str


class T2DMRAGEngine:
    def __init__(self) -> None:
        load_dotenv()

        self.provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
        self.embedding_provider = os.getenv("EMBEDDING_PROVIDER", "pinecone").strip().lower()

        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.ollama_chat_model = os.getenv("OLLAMA_CHAT_MODEL", "qwen2.5:3b").strip()
        self.ollama_embed_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text").strip()

        self.openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.openai_embedding_model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip()
        self.openai_chat_model = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini").strip()
        self.openai_client = None
        self.gemini_api_key = (os.getenv("GEMINI_API_KEY", "") or os.getenv("GOOGLE_API_KEY", "")).strip()
        self.gemini_chat_model = os.getenv("GEMINI_CHAT_MODEL", "gemini-2.5-flash").strip()
        if self.provider == "gemini" and not self.gemini_api_key:
            raise ValueError("LLM_PROVIDER=gemini but GEMINI_API_KEY is missing.")

        if self.provider == "openai" or self.embedding_provider == "openai":
            if not self.openai_api_key:
                raise ValueError("OpenAI is enabled but OPENAI_API_KEY is missing.")
            from openai import OpenAI

            self.openai_client = OpenAI(api_key=self.openai_api_key)

        self.pinecone_api_key = os.getenv("PINECONE_API_KEY", "").strip()
        self.pinecone_index_name = os.getenv("PINECONE_INDEX_NAME", "").strip()
        self.pinecone_namespace = os.getenv("PINECONE_NAMESPACE", "").strip() or None
        self.pinecone_embed_model = os.getenv("PINECONE_EMBED_MODEL", "llama-text-embed-v2").strip()
        self.top_k = int(os.getenv("PINECONE_TOP_K", "5"))

        self.pc = None
        self.index = None
        if self.pinecone_api_key and self.pinecone_index_name:
            self.pc = Pinecone(api_key=self.pinecone_api_key)
            self.index = self.pc.Index(self.pinecone_index_name)

    def _embed_query(self, query: str) -> list[float]:
        if self.embedding_provider == "pinecone":
            if self.pc is None:
                raise ValueError("EMBEDDING_PROVIDER=pinecone but Pinecone client is not configured.")
            try:
                # Pinecone Inference API embedding (matches hosted model dimensions).
                emb = self.pc.inference.embed(
                    model=self.pinecone_embed_model,
                    inputs=[query],
                    parameters={"input_type": "query", "truncate": "END"},
                )
                vector = emb[0]["values"]
                if not vector:
                    raise ValueError("Pinecone embedding response was empty.")
                return vector
            except Exception as e:
                error_text = str(e)
                if "RESOURCE_EXHAUSTED" in error_text or "429" in error_text or "Too Many Requests" in error_text:
                    raise RuntimeError(
                        f"Pinecone's monthly embedding quota for model '{self.pinecone_embed_model}' "
                        "has been reached for this account. Retrieval is unavailable until the quota "
                        "resets, the plan is upgraded, or EMBEDDING_PROVIDER is switched to a "
                        "re-embedded index."
                    ) from e
                raise ValueError(
                    f"Failed to embed query with Pinecone model '{self.pinecone_embed_model}': {e}"
                ) from e

        if self.embedding_provider == "openai":
            response = self.openai_client.embeddings.create(model=self.openai_embedding_model, input=query)
            return response.data[0].embedding

        # Ollama embedding
        payload = {"model": self.ollama_embed_model, "input": query}
        resp = requests.post(f"{self.ollama_base_url}/api/embed", json=payload, timeout=60)
        if resp.status_code != 200:
            legacy = requests.post(
                f"{self.ollama_base_url}/api/embeddings",
                json={"model": self.ollama_embed_model, "prompt": query},
                timeout=60,
            )
            legacy.raise_for_status()
            legacy_data = legacy.json()
            emb = legacy_data.get("embedding")
            if not emb:
                raise ValueError("Ollama embeddings response missing 'embedding'.")
            return emb

        data = resp.json()
        embeddings = data.get("embeddings") or []
        if not embeddings:
            raise ValueError("Ollama embed response missing 'embeddings'.")
        return embeddings[0]

    def _retrieve_context(self, query: str) -> list[RetrievedChunk]:
        if self.index is None:
            return []

        vector = self._embed_query(query)
        result = self.index.query(
            vector=vector,
            top_k=self.top_k,
            include_metadata=True,
            namespace=self.pinecone_namespace,
        )

        chunks: list[RetrievedChunk] = []
        for match in getattr(result, "matches", []) or []:
            metadata = match.metadata or {}
            text = str(metadata.get("text") or metadata.get("chunk") or "")
            source = str(metadata.get("source") or metadata.get("file") or "Unknown source")
            chunks.append(RetrievedChunk(id=str(match.id), score=float(match.score), text=text, source=source))
        return chunks

    def _build_prompt(
        self,
        drug_name: str,
        patient_symptoms: str,
        comorbidities: list[str],
        other_medications: list[str],
        retrieved_chunks: list[RetrievedChunk],
    ) -> str:
        context_lines = []
        for i, chunk in enumerate(retrieved_chunks, start=1):
            context_lines.append(f"[{i}] Source: {chunk.source} | Score: {chunk.score:.3f}\n{chunk.text}")
        context_text = "\n\n".join(context_lines) if context_lines else "No retrieved context available."

        return f"""
You are a clinical decision support assistant for Type 2 Diabetes medication safety review.

Patient medication under review: {drug_name}
Patient-reported symptoms: {patient_symptoms or 'None provided'}
Comorbidities: {', '.join(comorbidities) if comorbidities else 'None reported'}
Other medications: {', '.join([m for m in other_medications if m.strip()]) if other_medications else 'None reported'}

Retrieved reference context:
{context_text}

Task:
1. Identify potential medication-related adverse effects relevant to the symptoms.
2. Rate overall risk as LOW, MODERATE, or HIGH.
3. List urgent red flags requiring immediate escalation.
4. Provide practical clinical follow-up actions.
5. State uncertainty when evidence is weak.
6. Cite the reference number [n] for every adverse-effect claim. Do not state an effect or
   interaction that is not supported by the context or the patient data; say "not found in references" instead.

Return concise markdown with sections. The first line must be exactly
"Risk Level: LOW", "Risk Level: MODERATE" or "Risk Level: HIGH".
- Risk Level
- Possible ADR Links
- Immediate Red Flags
- Recommended Actions
- Evidence Notes
""".strip()

    def _generate_gemini(self, prompt: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_chat_model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": "You provide careful, concise, evidence-grounded clinical safety analysis."}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500,
                                 **({"thinkingConfig": {"thinkingBudget": 0}} if "2.5-flash" in self.gemini_chat_model else {})},
        }
        last = None
        for attempt in range(3):
            try:
                resp = requests.post(url, json=body, timeout=(15, 90),
                                     headers={"x-goog-api-key": self.gemini_api_key, "Content-Type": "application/json"})
                if resp.status_code in (429, 500, 503) and attempt < 2:
                    import time; time.sleep(5 * (attempt + 1)); continue
                if resp.status_code >= 400:
                    raise ValueError(f"Gemini generation failed ({resp.status_code}): {resp.text[:300]}")
                parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts) or "No analysis generated."
            except requests.exceptions.Timeout as e:
                last = e
        raise ValueError(f"Gemini generation timed out: {last}")

    def _generate_analysis(self, prompt: str) -> str:
        if self.provider == "gemini":
            return self._generate_gemini(prompt)
        if self.provider == "openai":
            completion = self.openai_client.chat.completions.create(
                model=self.openai_chat_model,
                temperature=0.2,
                messages=[
                    {
                        "role": "system",
                        "content": "You provide careful, concise, evidence-grounded clinical safety analysis.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )
            return completion.choices[0].message.content or "No analysis generated."

        ollama_prompt = "You provide careful, concise, evidence-grounded clinical safety analysis.\n\n" + prompt
        resp = requests.post(
            f"{self.ollama_base_url}/api/generate",
            json={
                "model": self.ollama_chat_model,
                "prompt": ollama_prompt,
                "stream": False,
                "options": {"temperature": 0.2},
            },
            timeout=120,
        )
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("error", resp.text)
            except Exception:
                detail = resp.text
            raise ValueError(
                f"Ollama generation failed ({resp.status_code}) for model "
                f"'{self.ollama_chat_model}': {detail}"
            )
        data = resp.json()
        return data.get("response", "No analysis generated.")

    def analyze_patient_medication(
        self,
        drug_name: str,
        patient_symptoms: str,
        comorbidities: list[str] | None = None,
        other_medications: list[str] | None = None,
    ) -> dict[str, Any]:
        comorbidities = comorbidities or []
        other_medications = other_medications or []

        symptom_text = " ".join(str(patient_symptoms or "").split())[:300]
        if symptom_text:
            query = f"{drug_name} adverse effects causing {symptom_text}; contraindications and monitoring"
        else:
            query = (
                f"{drug_name} adverse effects, contraindications, hypoglycemia risk, "
                f"monitoring recommendations in type 2 diabetes"
            )
        chunks = self._retrieve_context(query)
        prompt = self._build_prompt(
            drug_name=drug_name,
            patient_symptoms=patient_symptoms,
            comorbidities=comorbidities,
            other_medications=other_medications,
            retrieved_chunks=chunks,
        )

        analysis_text = self._generate_analysis(prompt)

        return {
            "drug": drug_name,
            "analysis": analysis_text,
            "sources": [{"source": c.source, "score": c.score, "id": c.id} for c in chunks],
        }
