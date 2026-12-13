"""Modulet e biznesit. Çdo modul ka të njëjtën strukturë (skedarët që s'i duhen, mungojnë):

    models.py      tabelat (SQLAlchemy)
    schemas.py     hyrjet/daljet (Pydantic)
    repository.py  pyetjet në databazë (vetëm këtu shkruhet SQL)
    service.py     logjika e biznesit (pa HTTP, pa HTML)
    deps.py        lidhja me FastAPI (Depends)
    api.py         endpoint-e JSON  -> /api/v1/...
    web.py         faqe HTML/HTMX

Rrjedha: api.py / web.py -> service.py -> repository.py -> models.py
"""
