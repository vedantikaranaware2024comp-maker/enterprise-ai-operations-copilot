# Agentic AI Learning & Demo Repository

This repository contains an earlier **Agentic AI learning and demo project** built while experimenting with LLM tool routing, Retrieval-Augmented Generation (RAG), Pandas query generation, and Streamlit prototypes.

> **Note:** This is an educational/experimental codebase, not a production-ready application. Several scripts are standalone prototypes or notebooks created while learning LangChain, LangGraph, Groq, ChromaDB, and Streamlit.

## What Is Included

### Multi-Agent, RAG & Tool Routing Demos
- `tools.py` — Helper functions for LLM-based tool selection (`select_tool`), PDF RAG with ChromaDB (`rag_tool`), and CSV Pandas code generation (`query_generator`).
- `chatbot.py` — Streamlit chat interface that routes user questions to either `query_generator` or `rag_tool`.
- `multi_agent.ipynb` — LangGraph `StateGraph` prototype with `Supervisor_Agent`, `Select_Agent`, `DB_Agent`, and `Files_Agent`.
- `RAG_pipeline.ipynb` — Step-by-step notebook demonstrating PDF text extraction, chunking, ChromaDB indexing, and Groq Q&A.
- `Android_guide.pdf` — Sample PDF document used in the RAG pipeline demos.

### Natural-Language to Pandas Query Experiments
- `query_generator.py` — Generates and executes Pandas code from natural-language questions over a CSV file.
- `employee_data_agent.py` & `run_employee_agent.py` — CLI demo querying across multiple employee CSV files.
- `query_gen.ipynb`, `query_gen_app.py`, `main.py` — Early query-generation notebook, Streamlit app, and script experiments.
- `db_files/` & root CSVs (`employee_details.csv`, `employee_leaves.csv`, `employee_projects.csv`) — Small synthetic demo datasets used for testing queries.

### Additional Learning Prototypes
- `notes_app.py` & `notes_pdf.py` — Streamlit apps for generating academic study notes (with Markdown/PDF export).
- `interview.py` — Streamlit app for generating technical interview questions and model answers.
- `whatsapp_bot.py` — Minimal Flask + Twilio webhook skeleton.
- `basic.ipynb` — Early Groq LLM prompt-testing notebook.
- `first_app.py` — Early Streamlit prompt prototype.
- `multi_agent_code.py` — Empty placeholder file.

## Environment Setup

1. Create and activate a Python virtual environment.
2. Install the required packages used by the script/notebook you want to run (such as `langchain-groq`, `langgraph`, `langchain-text-splitters`, `chromadb`, `pypdf`, `pandas`, `python-dotenv`, `streamlit`, `reportlab`, `flask`, `twilio`).
3. Copy `.env.example` to `.env` and add your own Groq API key:
   ```env
   GROQ_API_KEY=your_groq_api_key_here
   ```
