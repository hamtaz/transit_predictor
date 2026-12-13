## 8. Open questions

- Where does Entur publish the planned timetable for the next 7 days (needed for FR2)?
- Web/API stack: ASP.NET, Python, or both? (→ ADR)
- Does the SIRI-ET retention window differ on weekdays or during rush hour?

### Resolved

- Where the collector runs 24/7 → ADR-0002
- Entur rate limits and client identification → ADR-0003 (4 req/min, `ET-Client-Name` header)
