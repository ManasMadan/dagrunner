"""The helpdesk workflow: answer a product question from the FAQ, or acknowledge a ticket, then
work it turn by turn with an admin until the admin closes it.

Thin, like every package here: the graph and nodes load LangGraph, so they are imported by file
path (`managers.helpdesk.graph`).
"""
