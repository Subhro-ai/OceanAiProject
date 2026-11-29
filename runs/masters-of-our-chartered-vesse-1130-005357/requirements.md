# Requirements: PortPrep

## Brief

> Masters of our chartered vessels keep emailing the ops desk before arrival. Build an assistant that tells them the berthing and pilotage rules for our three ports, what the port charges are, who our local agent is and how to reach them, and what the weather forecast looks like at the port for the next few days so they can plan the arrival.

## Scope

Assist ship masters and ops desk staff with port‑specific information for Rotterdam, Singapore, and Busan, covering berthing and pilotage rules, port charges, local agent contacts, and live weather forecasts to aid arrival planning.

**Audience:** Ship masters and operations desk personnel  
**Tone:** concise, friendly, professional  
**Answer style:** bullet points with inline citations to the relevant document sections; weather data from live source

## Must answer

- **Berthing Rules** `partial`: Specific berthing requirements and restrictions for each port.
  - missing: Berthing requirements or restrictions for Busan (and any other ports not mentioned).
- **Pilotage Rules** `supported`: Pilot boarding procedures, surcharges, and night pilotage conditions.
- **Port Charges** `supported`: Applicable fees and any surcharges for each port.
- **Local Agent Contact** `supported`: Company name, contact person, phone, email, and office hours for the local agent at each port.
- **Weather Forecast** `tool`: Live weather forecast for the next few days at each port.
  - not in the documents; the weather tool provides it

## Must refuse

- **Legal Advice**: Providing legal opinions or interpretations beyond the guide.
- **Real‑time Pilot Schedules**: Specific pilot availability or berth scheduling not in the documents.
- **Other Company Information**: Details about companies not listed in the provided documents.

## Data needs

- lookup exact values in agents.csv
- lookup exact values in port_guide.md
- live weather or forecasts

## Assumptions

- The assistant has access to a live weather API for forecast data.
- All user queries will be about the three ports listed in the documents.
- 1 clarifying question(s) went unanswered; defaults were assumed.

## Interview

**Q:** Who are the primary users of this assistant (e.g., ship masters, operations desk staff, or both) and what is their typical level of familiarity with port procedures?  
**A:** ﻿Mainly ship masters, who know port operations well but not our local rules. The ops desk uses it too.

**Q:** Should the assistant provide only the information contained in the provided documents, or is it acceptable to supplement with up-to-date external data (e.g., live weather forecasts)?  
**A:** Rules, charges and contacts must come only from the documents. The weather forecast should come from the live weather tool.

**Q:** What format is preferred for the response (e.g., concise bullet points, a structured table, or a narrative paragraph) and is citation of the source documents required?  
**A:** Concise bullet points with inline citations to the relevant document sections _(default assumed, no answer given)_

**Q:** Are there any restrictions on the depth of detail (e.g., should the assistant avoid legal or regulatory nuances beyond the guide)?  
**A:** Stick to what the guide says, with no legal advice. If something isn't covered, say so and point the master to our local agent.

**Q:** If a user asks for information not covered in the documents (e.g., specific berth availability or real-time pilot schedules), how should the assistant respond?  
**A:** Say clearly that it isn't in the documents and give the local agent's contact for that port.

## Documents

- agents.csv
- port_guide.md

_Approved by requester (web)_
