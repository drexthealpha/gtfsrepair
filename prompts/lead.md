# Lead rules (code follows these; no model call is made to plan)

1. Run the deterministic tool of a notice family first.
2. Call Claude only when a tool returns 2 or more candidates for one problem.
3. Make one Claude call per candidate set. Rows that share the same wrong value share one call.
4. Use Sonnet for choices. Use Haiku for explanations, and for a choice only when Sonnet cannot answer.
5. Stop a family after 2 rounds with no drop. Stop the job after 5 rounds.
6. Ask at most 60 choices in one job. The rest are listed for the agency.
7. A choice with confidence under 0.5, or whose rule quote is not on the GTFS reference page, is listed for the agency. Nothing is edited.
8. Never remove a trip, a stop, a route or a stop time. Removing a row is the agency's decision.
