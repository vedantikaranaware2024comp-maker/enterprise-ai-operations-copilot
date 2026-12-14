from langchain_groq import ChatGroq
from dotenv import load_dotenv
from pypdf import PdfReader
import pandas as pd
import glob
import os
from langchain_text_splitters import RecursiveCharacterTextSplitter
load_dotenv()
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0
)
def select_tool(question):
    prompt = '''I will give you a question, you have to tell me which tool I need to access to get the answer.
    tools = ["query_generator", "rag_pipeline"]
    Your answer must be "query_generator" when we need to access a database or table.
    Your answer must be "rag_pipeline" when we need to access a plain text file.
    Return only the tool name.
    Question: {}
    '''.format(question)
    answer = llm.invoke(prompt).content.strip()
    return answer
def rag_tool(filename='android_guide.pdf', user_question=''):
    reader = PdfReader(filename)
    all_text = ''
    for page in reader.pages:
        all_text = all_text + (page.extract_text() or '')
    
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200
    )
    chunks = splitter.split_text(all_text)
    import chromadb
    client = chromadb.Client()
    vectordb = client.get_or_create_collection('android_docs')
    existing = vectordb.get()
    if existing['ids']:
        vectordb.delete(ids=existing['ids'])
    if not chunks:
        return "Answer not found."
    vectordb.add(
        documents=chunks,
        ids=['c' + str(i) for i in range(len(chunks))]
    )
    result = vectordb.query(
        query_texts=[user_question],
        n_results=min(4, len(chunks))
    )
    selected_chunks = result['documents'][0]
    prompt = '''You have to create an answer in the simplest way based on the given question and context.
    If you do not find the answer, say answer not found.
    Question={}
    Context={}
    '''.format(user_question, selected_chunks)
    response = llm.invoke(prompt)
    return response.content
def query_generator(user_question, folder='db_files'):


    tables = {}


    for file in os.listdir(folder):
        if file.endswith('.csv'):
            table_name = os.path.splitext(file)[0]
            filepath = os.path.join(folder, file)
            tables[table_name] = pd.read_csv(filepath)


    if not tables:
        return "No CSV files found in the db_files folder."


    table_info = {}


    for name, df in tables.items():
        table_info[name] = list(df.columns)


    prompt = '''You are a data analyst who writes pandas code
    to answer questions using multiple CSV files.


    Question: {}


    Available tables and their columns: {}


    A dictionary named "tables" contains the DataFrames.
    Access each DataFrame using tables["table_name"].
    Choose the appropriate table or tables for the question.
    If multiple tables are needed, use the relevant ones.


    Return executable Python code only.
    Store the final answer in a variable named "result".
    Do not include explanations, markdown, or print statements.
    If the question cannot be answered using the available tables,
    set result = "Answer not found."
    '''.format(user_question, table_info)


    result = llm.invoke(prompt)
    return result.content