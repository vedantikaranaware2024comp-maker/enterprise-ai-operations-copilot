
from langchain_groq import ChatGroq
import pandas as pd
from dotenv import load_dotenv
import re

load_dotenv()

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0
)


def query_generator(uploaded_file, question):
    df = pd.read_csv(uploaded_file)
    columns = list(df.columns)

    prompt = f"""
You are a data analyst who writes Pandas code.

Question: {question}

DataFrame variable name: df
Database columns: {columns}
Data types: {df.dtypes.to_dict()}

Write executable Python code to answer the question.

Rules:
1. Store the final answer in a variable named result.
2. Use only df and its available columns.
3. Use exact column names.
4. Before numeric calculations, convert numeric strings
   using pd.to_numeric(df['co
   lumn'], errors='coerce').
5. For averages, sums, minimums and maximums, use numeric data.
6. For string comparisons, ignore case using .str.lower().
7. Handle missing and invalid values appropriately.
8. Return only executable Python code.
9. Do not include explanations, Markdown or print statements.
"""

    response = llm.invoke(prompt)
    code = response.content.strip()

    # Remove Markdown code fences
    code = re.sub(r"^```(?:python)?\s*", "", code)
    code = re.sub(r"\s*```$", "", code)

    # Execute generated code
    namespace = {
        "df": df.copy(),
        "pd": pd
    }

    exec(code, namespace)

    if "result" not in namespace:
        raise ValueError("Generated code did not create result.")

    result = namespace["result"]

    return code, result
