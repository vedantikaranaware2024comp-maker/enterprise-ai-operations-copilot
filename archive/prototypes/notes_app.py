
import streamlit as st
from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.3
)

st.title("AI-Powered Notes Preparation")

year = st.selectbox("Select Year", [
    "First Year", "Second Year", "Third Year", "Final Year"
])

branch = st.text_input("Enter Branch")
subject = st.text_input("Enter Subject")
topic = st.text_input("Enter Topic")

if st.button("Create Notes"):
    if branch and subject and topic:
        prompt = f"""
        Prepare detailed academic notes for engineering students.

        Year: {year}
        Branch: {branch}
        Subject: {subject}
        Topic: {topic}

        Requirements:
        1. Explain every concept in simple English.
        2. Include definitions and examples.
        3. Add tables wherever useful.
        4. Include important points for exams.
        5. Provide reliable sources and reference links.
        6. Organize notes with clear headings and subheadings.
        7. Do not invent references or source links.

        Generate complete, well-structured notes.
        """

        with st.spinner("Preparing your notes..."):
            response = llm.invoke(prompt)
            notes = response.content

        st.markdown(notes)

        st.download_button(
            label="Download Notes",
            data=notes,
            file_name=f"{topic}_notes.md",
            mime="text/markdown"
        )
    else:
        st.warning("Please fill in all the fields.")
