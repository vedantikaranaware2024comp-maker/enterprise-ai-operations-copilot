
from query_generator import query_generator

with open("employee_db.csv", "rb") as file:
    code, answer = query_generator(
        file,
        "What is the average salary?"
    )

print("\nGenerated Code:")
print(code)

print("\nAnswer:")
print(answer)
