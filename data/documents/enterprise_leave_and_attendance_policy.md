# Enterprise Leave, Attendance & Approval Policy

**Document ID:** POL-HR-001  
**Department:** Human Resources  
**Access Level:** All Employees (`employee`, `manager`, `hr`, `administrator`)  
**Effective Date:** 2026-01-01  

## 1. Annual Leave Entitlements
Full-time employees receive the following annual paid leave allocations per calendar year:
- **Casual Leave:** 12 days per year for personal errands or short planned breaks.
- **Sick Leave:** 10 days per year for medical recovery or doctor appointments.
- **Earned / Annual Vacation Leave:** 15 days per year; minimum 10 business days of annual rest is strongly encouraged.

## 2. Leave Request & Notice Rules
1. Planned Casual or Earned leave requests of **3 or more days** must be submitted at least **5 business days in advance**.
2. Sick leave should be reported as early as possible on the day of absence. Sick leave exceeding **3 consecutive days** requires HR review and supporting documentation upon request.
3. Duplicate or overlapping leave requests for the same dates are automatically blocked by the Operations Copilot workflow engine.
4. Leave requests cannot exceed the employee's remaining available leave balance for that leave type.

## 3. Approval Authority & Separation of Duties
- Every leave request transitions through `pending_approval` before taking effect.
- **Manager Approval:** Requests are routed to the employee's assigned manager (or an HR administrator when no manager is assigned).
- **No Self-Approval:** Employees and AI agents are strictly prohibited from approving their own leave requests.
- **Auditability:** All submissions, approvals, rejections, and cancellations record the actor ID, role, decision comment, and UTC timestamp in the audit log.

## 4. Attendance & Overtime Guidelines
- Standard full-time working week is 40 hours (Monday–Friday).
- Recurring overtime is tracked in HR workforce analytics to detect burnout risk and department workload imbalance.
