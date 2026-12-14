
import streamlit as st
import io
import re
import html

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
)

load_dotenv()

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.3
)

st.title("AI-Powered Notes Preparation")

year = st.selectbox(
    "Select Year",
    ["First Year", "Second Year", "Third Year", "Final Year"]
)

branch = st.text_input("Enter Branch")
subject = st.text_input("Enter Subject")
topic = st.text_input("Enter Topic")


def create_pdf(notes):
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=45,
        leftMargin=45,
        topMargin=45,
        bottomMargin=45
    )

    styles = getSampleStyleSheet()

    styles.add(ParagraphStyle(
        name="MainTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        fontSize=20,
        leading=25,
        spaceAfter=18
    ))

    styles.add(ParagraphStyle(
        name="Section",
        parent=styles["Heading2"],
        fontSize=14,
        leading=18,
        spaceBefore=12,
        spaceAfter=7
    ))

    styles.add(ParagraphStyle(
        name="BodyTextCustom",
        parent=styles["BodyText"],
        fontSize=10,
        leading=15,
        spaceAfter=6
    ))

    story = [
        Paragraph(html.escape(topic) + " - Notes", styles["MainTitle"]),
        Paragraph(
            f"<b>Year:</b> {html.escape(year)}<br/>"
            f"<b>Branch:</b> {html.escape(branch)}<br/>"
            f"<b>Subject:</b> {html.escape(subject)}",
            styles["BodyTextCustom"]
        ),
        Spacer(1, 15)
    ]

    lines = notes.splitlines()
    i = 0

    def format_text(text):
        text = html.escape(text.strip())
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
        text = re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)
        return text

    while i < len(lines):
        line = lines[i].strip()

        if not line:
            i += 1
            continue

        # Markdown tables
        if "|" in line and i + 1 < len(lines):
            next_line = lines[i + 1].strip()

            if re.match(r"^\|?[\s|:-]+\|?$", next_line):
                raw_rows = []

                while i < len(lines) and "|" in lines[i]:
                    cells = [
                        cell.strip()
                        for cell in lines[i].strip().strip("|").split("|")
                    ]

                    if not all(
                        re.fullmatch(r"[:\-\s]+", cell or "-")
                        for cell in cells
                    ):
                        raw_rows.append(cells)

                    i += 1

                if raw_rows:
                    col_count = max(map(len, raw_rows))
                    data = []

                    for row in raw_rows:
                        row += [""] * (col_count - len(row))
                        data.append([
                            Paragraph(format_text(cell), styles["BodyTextCustom"])
                            for cell in row
                        ])

                    table = Table(
                        data,
                        colWidths=[
                            (A4[0] - 90) / col_count
                        ] * col_count,
                        repeatRows=1
                    )

                    table.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, 0),
                         colors.HexColor("#DCE6F1")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5)
                    ]))

                    story.extend([table, Spacer(1, 10)])

                continue

        # Headings
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            story.append(Paragraph(
                format_text(heading), styles["Section"]
            ))

        # Bullet points
        elif line.startswith(("- ", "* ", "+ ")):
            story.append(Paragraph(
                "&#8226; " + format_text(line[2:]),
                styles["BodyTextCustom"]
            ))

        # Numbered lists
        elif re.match(r"^\d+[\.)]\s+", line):
            story.append(Paragraph(
                format_text(line),
                styles["BodyTextCustom"]
            ))

        # Normal paragraphs
        else:
            story.append(Paragraph(
                format_text(line),
                styles["BodyTextCustom"]
            ))

        i += 1

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


if st.button("Create Notes"):
    if not branch.strip() or not subject.strip() or not topic.strip():
        st.warning("Please fill in all the fields.")

    else:
        prompt = f"""
        Prepare comprehensive academic notes for engineering students.

        Year: {year}
        Branch: {branch}
        Subject: {subject}
        Topic: {topic}

        Requirements:
        1. Explain every concept in simple English.
        2. Include definitions, examples, and applications.
        3. Include useful comparison tables.
        4. Add important exam points and advantages/disadvantages
           wherever relevant.
        5. Include a conclusion and reliable reference sources.
        6. Use headings, subheadings, bullet points, and Markdown tables.
        7. Do not invent sources or reference URLs.
        8. Make the notes detailed, accurate, and exam-oriented.
        """

        try:
            with st.spinner("Generating your notes..."):
                response = llm.invoke(prompt)
                notes = response.content

            st.session_state["notes"] = notes
            st.success("Notes created successfully!")

        except Exception as e:
            st.error(f"Error generating notes: {e}")


if "notes" in st.session_state:
    st.subheader("Generated Notes")
    st.markdown(st.session_state["notes"])

    try:
        pdf_data = create_pdf(st.session_state["notes"])

        st.download_button(
            label="Download Notes as PDF",
            data=pdf_data,
            file_name="academic_notes.pdf",
            mime="application/pdf"
        )

    except Exception as e:
        st.error(f"Error creating PDF: {e}")
