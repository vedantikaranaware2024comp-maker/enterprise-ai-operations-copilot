
import streamlit as st


from tools import *



if 'messages' not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg['role']):
        st.markdown(msg['message'])
        
question = st.chat_input('Enter question')


if question:
    st.session_state.messages.append({'role':'user', 'message':question})
    with st.chat_message('user'):
        st.markdown(question)

    decision = select_tool(question)

    if decision == "query_generator":
         answer = query_generator(question)
    else:
         answer = rag_tool(filename='android_guide.pdf', user_question=question)
    

    if answer:
         st.session_state.messages.append({'role':'assistant', 'message':answer})
         with st.chat_message('assistant'):
                     st.markdown(answer)
