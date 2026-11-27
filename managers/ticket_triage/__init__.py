"""The ticket_triage workflow: classify a ticket, draft a reply, approve if high severity, send.

Thin, like every package here: the graph and nodes load LangGraph, so they are imported by file
path (`managers.ticket_triage.graph`).
"""
