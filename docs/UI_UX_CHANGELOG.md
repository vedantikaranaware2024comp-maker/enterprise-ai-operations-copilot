# UI / UX Redesign Changelog (`docs/UI_UX_CHANGELOG.md`)

## Design System & Visual Identity
- **Theme Configuration (`.streamlit/config.toml`):** Light neutral canvas (`#F8FAFC`), crisp white content surfaces (`#FFFFFF`), deep navy-slate ink (`#0F172A`), and restrained enterprise teal accent (`#0F766E`).
- **Shared Theme Module (`app/ui/theme.py`):**
  - Deep navy sidebar (`#0F172A`) with styled user identity & active LLM diagnostic card, subtle dividers, and clean workspace navigation.
  - Consistent KPI cards with crisp top accent borders (`#0F766E`) and tabular numerals (`font-variant-numeric: tabular-nums`).
  - Standardized `render_page_header()` (title, subtitle, role/scope badge, hairline divider) and `render_provenance_footer()` across all pages.
  - Unified Plotly chart template (`apply_chart_style()`) with cohesive `ENTERPRISE_PALETTE`, white plot backgrounds, subtle horizontal gridlines, clean horizontal legends, and readable axis labels.

## Page-by-Page Redesign Improvements
1. **Login Page (`main.py`):** Two-column enterprise sign-in layout pairing platform architecture/diagnostics overview with a bordered sign-in card and local bootstrap guidance.
2. **Executive Dashboard (`app/ui/pages_analytics.py`):** Structured 4x2 KPI hierarchy, RBAC-aware financial restriction indicators, and labeled Plotly portfolio health + priority/CSAT charts.
3. **HR & Workforce Analytics:** Dynamic role-scoped department dropdown, 5-column KPI bar, department headcount/attrition chart, overtime attrition chart, and tabbed Department/Leave tables.
4. **Project Management Analytics:** Status filter + name/manager search box, donut status chart, horizontal resource allocation chart (accurately scoped to filtered projects), and paginated portfolio table.
5. **Financial Analytics:** Validated date-range + region filters, Revenue/Cost/Profit/Margin KPIs, monthly trend line chart, and regional/category margin charts.
6. **Operations & Customer Insights:** Shipment mode filter + horizontal top-countries bar chart; priority filter + priority/channel CSAT charts + category breakdown table.
7. **Report Center:** Domain-specific filter controls passed directly into ReportLab PDF headers and CSV exports.
8. **AI Operations Assistant (`app/ui/pages_operations.py`):** Provider/model status badge, 1-click quick prompt chips, clean Markdown table formatting for SQL results (`sql_rows`), expandable Execution Trace & Sources panel, and unmistakable fallback/error banners.
9. **Knowledge Base & RAG:** Passage evidence cards with cosine distance, Indexed Document Registry, and HR/Admin Upload + **Delete Document** controls.
10. **Database Assistant, Leave Management, Approval Center & Admin Pages (`app/ui/pages_admin.py`):** Two-column Leave Submission + History layout, bordered Approval Center cards, searchable/filterable Audit Logs, and Evaluation category pass-rate chart.
11. **Deprecated API Cleanup:** Replaced deprecated `use_container_width=True` with `width="stretch"` across all charts, dataframes, and buttons.
