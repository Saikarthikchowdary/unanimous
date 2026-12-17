"""M7: multi-step assistants built as LangGraph graphs, run as M4 jobs, checkpointed in data/runs.db.

    common.py         JSON from the model (one repair), temporary vs permanent failures, the parallel-part rule
    runtime.py        RunService: start, resume, replay, branch, compare, steps, state, cancel
    meetings.py       the meeting notes analyzer (+ commitments and trends)
    presentations.py  the presentation creator (Jinja2 templates, brand files, SVG charts)
    email.py          the email assistant (sensitive content masked; nothing is ever sent)
"""
