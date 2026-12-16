"""M6: knowledge and RAG - answers from the user's own documents, with sources, inside the boundary.

    parsers.py     read files (md, txt, csv, html, json, pdf, docx, xlsx, pptx) into located sections
    chunking.py    cut sections into passages; recognise versions of a document by its name
    models.py      the local embedder and re-ranker (offline; fakes for tests)
    indexer.py     incremental, crash-safe indexing of a source (runs as a background job)
    retrieval.py   keyword + meaning search, fusion, re-ranking, with the reason for every rank
    conflicts.py   possible contradictions between documents
    tables.py      exact answers from spreadsheets (read-only SQL in memory)
    evaluate.py    the tracked quality score on the user's own question set
    service.py     KnowledgeService: what the API, CLI, jobs and assistants use
"""
