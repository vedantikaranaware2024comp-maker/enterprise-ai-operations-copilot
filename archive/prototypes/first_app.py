import streamlit as st
from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()
lim = ChatGroq(model='openai/gpt-oss-120b' , temperature=1)

st.title('AI Powered Medicine Recommendation')

symptoms = st.text_input('Enter symptoms')


prompt = '''Act as a health information assistant. Based on these symptoms: {},
suggest safe home remedies, dietary changes, and lifestyle tips.
Explain possible causes, warning signs, and when to consult a doctor.
Use simple English and avoid giving a definite diagnosis or unsafe
medical advice.
'''.format(symptoms)

if st.button('Suggest'):
    response = lim.invoke(prompt)
    st.write(response.text)
