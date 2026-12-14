# Information Security & Data Governance Policy

**Document ID:** POL-SEC-002  
**Department:** Security & IT Governance  
**Access Level:** All Employees (`employee`, `manager`, `hr`, `administrator`)  
**Effective Date:** 2026-01-01  

## 1. Role-Based Access Control (RBAC)
System access is enforced server-side across the UI, database queries, analytics, workflows, and document retrieval:
- **Employee:** Can view personal profile, personal leave balances/requests, public company policies, and non-confidential operational summaries. Cannot access other employees' salaries or confidential HR compensation files.
- **Manager:** Can view team members in their department, team project allocations, team analytics, and approve/reject leave requests assigned to them.
- **HR:** Can access workforce, attrition, leave, and compensation analytics across departments, generate HR reports, and manage employee records.
- **Administrator:** Full governance access including user/role management, system audit logs, evaluation metrics, and knowledge-base administration.

## 2. Database & AI Query Safety Rules
1. Natural-language database queries may **only** execute read-only `SELECT` statements against allowlisted tables and columns.
2. Executing LLM-generated Python code (`exec`/`eval`) against enterprise data is strictly forbidden.
3. Data modification statements (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`) are blocked by SQL AST validation.
4. Sensitive fields such as password hashes, session tokens, and customer personal emails are never exposed to the Database Assistant.

## 3. Secrets & Credential Hygiene
- API keys (`GROQ_API_KEY`, database passwords, session secrets) must live exclusively in `.env` or secret managers and must never be committed to source control or logged.
