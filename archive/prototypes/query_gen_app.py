import streamlit as st
from langchain_groq import ChatGroq
import pandas as pd
from dotenv import load_dotenv
load_dotenv()
st.title('Query Generator')
llm = ChatGroq(model='openai/gpt-oss-120b' , temperature=0)
df = pd.read_csv('employee_db.csv')

question = st.text_input('Ask Question')
columns = list(df.columns)
prompt = '''You are a data analyst who can write pandas code based on given question.
Write a python code to get the answer of following questions.
question:{}
dataframe variable name is df.
database columns:{}.
output format:You must give output as a executable python code.
output result must be stored in variable named "result".
Striclty do not provide any extra information or print statements other than code which cannot 
be direclty executed by exec() function of python.

  '''.format(question, columns)


if st.button('Get Answer'):
    response = llm.invoke(prompt)
    st.write(response.content)
    exec(response.content)
    st.write('Answer is: '+str(result))


