# Requirements: PortPrep

## Brief

> Masters of our chartered vessels keep emailing the ops desk before arrival. Build an assistant that tells them the berthing and pilotage rules for our three ports, what the port charges are, who our local agent is and how to reach them, and what the weather forecast looks like at the port for the next few days so they can plan the arrival.

## Scope

Provide masters of chartered vessels with concise, document‑grounded information on berthing and pilotage rules, port charges, local agent contacts, and live weather forecasts for Rotterdam, Singapore, and Busan, enabling efficient arrival planning.

**Audience:** Masters of chartered vessels and operations desk staff  
**Tone:** plain, concise, practical  
**Answer style:** bullet points with inline citations to the relevant document sections; short, precise statements

## Must answer

- **Berthing rules** `partial`: Specific berthing requirements and restrictions for each port.
  - missing: Pilotage requirements, weather‑related berthing restrictions, port charge details, agent contact information, and general pre‑arrival notice procedures are not berthing rules.
- **Pilotage rules** `supported`: Pilot boarding procedures, surcharges, and night pilotage conditions.
- **Port charges** `partial`: Applicable fees and any surcharges for each port.
  - missing: Other possible surcharges or additional fees beyond the listed dues and agency fees (e.g., pilotage surcharges, special handling fees)
- **Local agent contact** `supported`: Agent company, contact name, phone, email, and office hours for each port.
- **Weather forecast** `tool`: Live forecast for the next few days at the port.
  - not in the documents; the weather tool provides it

## Must refuse

- **Legal advice**: Interpretation of laws or regulations beyond the guide.
- **Real‑time berth availability**: Current berth occupancy or pilot schedules not in the documents.
- **External company information**: Details about companies not listed in the provided documents.

## Data needs

- lookup exact values in agents.csv
- live weather or forecasts

## Assumptions

- The assistant will not access any external data except for live weather forecasts.
- All user queries will be about the five must_answer topics or will be declined if outside scope.
- 2 clarifying question(s) went unanswered; defaults were assumed.

## Interview

**Q:** Who are the primary users of this assistant (e.g., ship masters, operations desk staff, or both) and what is their typical level of familiarity with port procedures?  
**A:** Mainly the masters of our chartered vessels, with the operations desk using it to answer their emails. Masters know port procedures well in general, but not the specific rules at Rotterdam, Singapore and Busan, so keep answers short, practical and precise.

**Q:** Should the assistant provide only the information contained in the provided documents, or is it acceptable to supplement with up-to-date external data (e.g., live weather forecasts)?  
**A:** Use only the provided documents for port rules, charges and agent contacts. The one exception is the weather: use a live forecast for the next few days at the port, and say that it is a live forecast. Do not use any other outside information, and if the documents don't cover something, say so and point the master to the local agent.

**Q:** What format is preferred for the response (e.g., concise bullet points, a structured table, or a narrative paragraph) and is citation of the source documents required?  
**A:** Concise bullet points with inline citations to the relevant document sections _(default assumed, no answer given)_

**Q:** Are there any restrictions on the depth of detail (e.g., should the assistant avoid legal or regulatory nuances beyond the guide)?  
**A:** Stay within what the guide says. State the rules, limits and charges exactly, with the relevant exceptions, but do not interpret laws or regulations or give legal advice. For anything beyond the guide, say it isn't covered and refer the master to the local agent. Keep answers short.

**Q:** If a user asks for information not covered in the documents (e.g., specific berth availability or real-time pilot schedules), how should the assistant respond?  
**A:** Acknowledge the limitation and suggest contacting the local agent or operations desk for up-to-date details _(default assumed, no answer given)_

## Documents

- agents.csv
- port_guide.md

_Approved by requester (web)_
