"""The service layer: the assistant's application rules for calendar, tasks, notes and files.

Nothing here knows about HTTP. The local API (assistant/api), the command line and, from M5,
the agents all call these same classes, so a rule written once applies everywhere.
Build the whole set with assistant.services.container.build_services().
"""
