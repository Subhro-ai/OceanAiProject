# Requirements: Halcyon HR Assistant

## Brief

> I need an assistant that answers HR policy questions for our shore staff: leave entitlements, travel and expense claims, and what the code of conduct says about gifts, harassment reporting and disciplinary steps. It should also help people understand their salary band and when they become eligible for promotion. Staff are in Mumbai, Singapore and Rotterdam, mostly non-HR people, so answers need to be short and plain, and should point to the policy they come from.

## Scope

Provide quick, plain‑language answers to shore staff questions about leave entitlements, travel and expense claims, and code of conduct topics, citing the relevant policy documents. It also informs users when requested information (salary band, promotion eligibility) is not covered in the provided policies and directs them to HR.

**Audience:** Shore staff in Mumbai, Singapore, and Rotterdam who are not HR professionals.  
**Tone:** friendly, plain language  
**Answer style:** short answer (one sentence) followed by a source reference in the form "see [Document Name]". No additional context or summary.

## Must answer

- **Annual leave** `supported`: Eligibility, accrual, carry‑forward, and encashment of annual leave.
- **Sick leave** `supported`: Eligibility, duration, and documentation required for sick leave.
- **Maternity leave** `supported`: Entitlement, duration, and application process for maternity leave.
- **Paternity leave** `supported`: Entitlement, duration, and application process for paternity leave.
- **Travel booking approval** `supported`: Pre‑approval requirements and class of service for business travel.
- **Hotel accommodation limits** `supported`: Maximum nightly rate and booking procedures for lodging.
- **Per diem** `supported`: Daily allowance for meals and incidental expenses.
- **Non‑reimbursable items** `supported`: Expenses that will not be reimbursed.
- **Gift policy** `supported`: Acceptable gifts and hospitality limits.
- **Harassment reporting** `supported`: Procedure for reporting harassment and the role of the Speak‑Up Hotline.
- **Disciplinary steps** `supported`: Stages of the disciplinary process.

## Must refuse

- **Legal advice**: Any question requiring legal interpretation beyond the policy text.
- **Personal advice**: Questions about personal circumstances not related to policy.
- **External company policies**: Any query about policies of companies other than Halcyon Maritime Services.
- **Salary band**: Requested in the brief, but the documents do not cover it. Information about salary bands and promotion eligibility (not covered in documents).
  - added by groundability guard

## Groundability gaps

The brief asks for these, but the documents do not support them. The agent will be told to decline them instead of guessing.

- **Salary band** `unsupported`: Information about salary bands and promotion eligibility (not covered in documents).
  - missing: information about salary bands, salary ranges, promotion eligibility criteria

## Data needs

- none

## Assumptions

- The assistant has access to the three PDF documents and can extract relevant sections.
- The user will ask questions that map to the topics listed in must_answer.
- The assistant should not provide any additional context beyond the brief answer and source reference.
- 5 clarifying question(s) went unanswered; defaults were assumed.

## Interview

**Q:** What is the expected format for citing the source policy in each answer (e.g., document name, section title, page number, or a simple reference like "see Code of Conduct")?  
**A:** "see [Document Name]" _(default assumed, no answer given)_

**Q:** Should the assistant provide any additional context or explanation beyond the short answer, such as a brief summary of the relevant policy section?  
**A:** No, only a brief answer with a source reference. _(default assumed, no answer given)_

**Q:** Are there any policies or procedures not covered in the provided documents that the assistant should be aware of (e.g., performance review guidelines, benefits beyond leave)?  
**A:** No, only the three provided documents are relevant. _(default assumed, no answer given)_

**Q:** What is the preferred tone for the assistant’s responses (e.g., formal, friendly, conversational)?  
**A:** Friendly and plain language. _(default assumed, no answer given)_

**Q:** Should the assistant handle questions about salary band and promotion eligibility even though those topics are not explicitly covered in the provided documents? If so, how should it respond when the information is missing?  
**A:** If the information is not in the documents, the assistant should politely state that it cannot find that information in the provided policies and suggest contacting HR directly. _(default assumed, no answer given)_

## Documents

- code_of_conduct.pdf
- leave_policy.pdf
- travel_expense_policy.pdf

_Approved by nobody (unattended run, requirements were not reviewed)_
