import json
import streamlit as st
from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()

# Initialize Groq LLM
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.3
)

# App title
st.title("Technical Interview Question Generator")

# User inputs
job_role = st.text_input("Enter Job Role")
technology = st.text_input("Enter Technology / Tech Stack")

experience_level = st.selectbox(
    "Select Experience Level",
    ["Junior (0-2 years)", "Mid-Level (3-5 years)", "Senior (5+ years)", "Lead / Principal"]
)

difficulty_level = st.select_slider(
    "Select Difficulty Level",
    options=["Easy", "Medium", "Hard", "Expert"]
)

# Generate interview questions
if st.button("Generate Interview Questions"):

    if not job_role.strip() or not technology.strip():
        st.warning("Please fill in both Job Role and Technology.")

    else:
        prompt = f"""
        You are an expert technical interviewer.
        
        Generate technical interview questions based on the following specifications:
        Job Role: {job_role}
        Technology/Stack: {technology}
        Experience Level: {experience_level}
        Difficulty Level: {difficulty_level}

        Requirements:
        1. Generate 3 distinct technical interview questions tailored to the level and role.
        2. Provide a clear, detailed model answer for each question.
        3. Provide 1-2 relevant follow-up questions for each primary question.
        4. Use structured Markdown with clear headings (e.g., ### Question X, **Answer:**, **Follow-up Questions:**).
        """

        try:
            with st.spinner("Generating interview questions..."):
                response = llm.invoke(prompt)
                st.session_state["questions"] = response.content

            st.success("Questions generated successfully!")

        except Exception as e:
            st.error(f"Error generating questions: {e}")

# Display generated questions
if "questions" in st.session_state:
    st.subheader("Generated Questions & Answers")
    st.markdown(st.session_state["questions"])