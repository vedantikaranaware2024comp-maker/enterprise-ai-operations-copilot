# Enterprise Dataset Sources, Provenance & Quality Audit

All datasets used in this application are legally accessible public/open datasets or clean synthetic demonstration datasets. **None of these datasets represent private corporate data, and none are misrepresented as real internal company records.**

---

## 1. Dataset Inventory & Provenance

| Dataset | Domain | Original Source & Mirror | License / Terms | Data Nature | Raw Rows / Cols | Cleaned Rows Loaded |
|---|---|---|---|---|---|---|
| **IBM HR Analytics Employee Attrition & Performance** (`ibm_hr_attrition.csv`) | HR, Attrition, Overtime, Performance | IBM Watson Analytics / Kaggle (`WA_Fn-UseC_-HR-Employee-Attrition.csv`), raw mirror `dasarpai/DAI-Datasets` | Public educational / IBM Watson sample dataset | **Synthetic / Simulated** | 1,470 / 35 | 1,470 |
| **Project Management Dashboard Dataset** (`project_management.csv`) | Project budgets, schedules, health, managers | GitHub `stephenaigner/Project-Management-Dashboard` (`Project Management Data 1.csv`) | Public GitHub educational sample | **Simulated** | 97 / 17 | 97 |
| **Sample Superstore Sales Dataset** (`superstore_sales.csv`) | Revenue, sales orders, discounts, profit, regions | Tableau Software BI benchmark dataset, raw mirror `leonism/sample-superstore` | Public Domain / Tableau educational sample | **Simulated** | 10,800 / 21 | 9,994 *(806 non-order sheet rows removed)* |
| **SCMS Supply Chain Delivery Dataset** (`scms_supply_chain.csv`) | Supply chain shipments, freight, lead times | USAID / JSI Supply Chain Management System (`SCMS Dataset.csv`), mirror `Prashant-Abbi/Supply-Chain-Management` | Public U.S. government / open health logistics dataset | **Historical / Anonymized Operational** | 10,324 / 33 | 10,324 |
| **Customer Support Ticket Dataset** (`customer_support_tickets.csv`) | Support tickets, SLA response/resolution, CSAT | Kaggle Customer Support Ticket dataset mirror `sksubhadeep/Customer-Ticket-Analysis` | Public Kaggle educational dataset | **Synthetic** (`@example.com` emails) | 8,469 / 17 | 8,469 *(PII excluded from SQL allowlist)* |
| **Original Demo Employee CSVs** *(Archived)* (`archive/sample_experiments/employee_*.csv`) | Legacy toy employee/leave/project CSVs | Original repository | Author-created toy demo data | **Synthetic / Experimental** | 4–5 rows each | **Archived** (unused by `etl.py`; kept out of active app) |
| **OpenGov Foundation HR Manual** (`data/documents/opengov_hr_manual.md`) | Workplace policy & HR handbook | GitHub `opengovfoundation/hr-manual` | CC0 / Public Domain open-source template | **Public Open-Source Policy Manual** | 252 lines | Indexed in ChromaDB (`all` roles, 36 chunks) |
| **Enterprise Policy & SOP Docs** (`data/documents/*.md`, `permissions.json`) | Leave policy, Security/RBAC, Confidential HR guidelines, Ops SOP | Authored specifically to align with the Copilot's DB schema & explicit ACL manifest | Project MIT / educational docs | **Simulated Enterprise Policies** | 4 Markdown docs + `permissions.json` | Indexed in ChromaDB with explicit role ACLs (17 chunks) |
| **Legacy Prototype PDF** *(Archived)* (`archive/reference_docs/`) | Legacy RAG prototype PDF from early learning script | Preserved from original repository outside active app | Public device user guide | **Obsolete / Excluded** | 62 pages (2.8 MB) | **Purged from ChromaDB & excluded from active KB** |

---

## 2. Observed Data Quality Issues & Cleaning Rules Implemented

1. **`superstore_sales.csv` (10,800 raw -> 9,994 clean rows):**
   - **Observed issue:** The CSV mirror concatenated Tableau's `People` (5 rows) and `Returns` (~801 rows) sheets at the bottom, leaving 806 rows with `Order Date = NaN` and invalid `Row ID` strings (`'Person'`, `'Anna Andreadi'`, etc.).
   - **Cleaning applied:** Filter strictly to rows where `Order Date` and `Sales` are present and `Row ID` parses as an integer; derive `cost_amount = round(sales - profit, 2)` deterministically so Financial Analytics can report Revenue, Cost/Expenses, and Profit accurately.
2. **`project_management.csv` (97 rows):**
   - **Observed issue:** `Budget` is formatted as currency strings (`"$2,000.00"`), and `Start Date` / `Planned Date` / `End Date` mix `DD/MM/YYYY` and `D/M/YY` formats.
   - **Cleaning applied:** Strip `$` and `,` to parse numeric `budget`; parse dates with `dayfirst=True, format="mixed"`. Note `% Complete` is stored as `0.0–1.0` float (`0.93` = 93%); normalized to `0–100` percentage in DB (`completion_pct`).
3. **`scms_supply_chain.csv` (10,324 rows):**
   - **Observed issue:** Missing values in `Shipment Mode` (360), `Weight (Kilograms)` (3,952), `Freight Cost (USD)` (4,126), and `Line Item Insurance (USD)` (287); dates are formatted `DD-MM-YYYY`.
   - **Cleaning applied:** Fill missing `Shipment Mode` with `"Unspecified"`, preserve nulls on missing numeric weights/freight (never impute fake costs!), parse dates cleanly, and compute `delivery_delay_days = (delivered_date - scheduled_date).days` where both dates exist.
4. **`customer_support_tickets.csv` (8,469 rows):**
   - **Observed issue:** Only closed/resolved tickets (2,769 rows) have `Customer Satisfaction Rating` and `Time to Resolution`; 5,700 open/pending tickets legitimately have `NULL` resolution and CSAT. `Customer Email` contains synthetic `@example.com` strings.
   - **Cleaning applied:** Preserve `NULL` CSAT for unresolved tickets (so `AVG(csat_score)` is never skewed by zero-filling!); exclude `customer_email` and `customer_name` from Database Agent SQL allowlists as a PII-hygiene rule.
5. **Archived Experimental Files (`archive/sample_experiments/` & `archive/reference_docs/`):**
   - **Classification:** Unused/obsolete experimental data (`employee_details.csv`, `employee_leaves.csv`, `employee_projects.csv`, and legacy prototype reference PDF).
   - **Action taken:** Removed stale prototype chunks (114 chunks) safely from persistent ChromaDB + `document_records`, moved legacy files to `archive/`, added `purge_stale_chunks()` guard, and enforced explicit ACL permissions via `data/documents/permissions.json`. Active ChromaDB contains strictly the 5 enterprise policy/handbook documents (53 chunks).

---

## 3. Relational Limitations (Honest Disclosure)

- Because the HR (`ibm_hr_attrition.csv`), Superstore (`superstore_sales.csv`), SCMS (`scms_supply_chain.csv`), Project Management (`project_management.csv`), and Support (`customer_support_tickets.csv`) datasets come from separate public benchmarks, **we do not invent artificial foreign keys between unrelated datasets** (for example, Superstore retail customer orders are not falsely linked to USAID SCMS pharmaceutical shipments).
- Within the core **HR + Projects + Leaves + Approvals + Users + Audit** tables, full relational foreign keys (`departments`, `employees`, `users`, `projects`, `employee_projects`, `leave_requests`, `leave_balances`, `approval_records`, `audit_events`) are strictly enforced.
- Ingesting real company CSVs in the future uses the exact same `app/database/etl.py` loader functions (`load_hr_dataframe`, `load_projects_dataframe`, `load_sales_dataframe`, `load_supply_chain_dataframe`, `load_tickets_dataframe`), allowing demonstration datasets to be replaced cleanly.
