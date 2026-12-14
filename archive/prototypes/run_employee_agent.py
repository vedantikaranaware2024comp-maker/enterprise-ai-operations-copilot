
from employee_data_agent import query_generator

with open("employee_details.csv") as details, \
     open("employee_leaves.csv") as leaves, \
     open("employee_projects.csv") as projects:

    question = input("Enter your question: ")

    answer, files = query_generator(
        details, leaves, projects, question
    )

    print("Answer:", answer)
    print("Source files:", files)
