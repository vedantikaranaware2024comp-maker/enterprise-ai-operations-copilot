
from langchain_groq import ChatGroq
import pandas as pd
from dotenv import load_dotenv
import re

load_dotenv()

llm = ChatGroq(model="openai/gpt-oss-120b", temperature=0)


def query_generator(details_file, leaves_file, projects_file, question):

    df_details = pd.read_csv(details_file)
    df_leaves = pd.read_csv(leaves_file)
    df_projects = pd.read_csv(projects_file)

    prompt = f"""
Answer the question using Pandas.

Question: {question}

df_details columns: {list(df_details.columns)}
df_leaves columns: {list(df_leaves.columns)}
df_projects columns: {list(df_projects.columns)}

Use the correct DataFrame.
Use multiple DataFrames if required.
Store the answer in result.
Store used filenames in source_files.
Return only Python code.
"""

    response = llm.invoke(prompt)
    code = response.content.strip()

    code = re.sub(r"^```(?:python)?\s*", "", code)
    code = re.sub(r"\s*```$", "", code)

    data = {
        "df_details": df_details,
        "df_leaves": df_leaves,
        "df_projects": df_projects,
        "pd": pd
    }

    exec(code, data)

    return data["result"], data.get("source_files", [])
