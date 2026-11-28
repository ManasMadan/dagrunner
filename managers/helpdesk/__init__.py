"""The helpdesk workflow: answer a product question from the FAQ, or acknowledge a ticket, draft
a reply and wait for an admin before sending it.

Thin, like every package here: the graph and nodes load LangGraph, so they are imported by file
path (`managers.helpdesk.graph`).
"""
