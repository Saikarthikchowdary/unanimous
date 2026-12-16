"""Spreadsheet questions answered by CALCULATING, not by reading text and guessing.

A table (a CSV file, or one sheet of an .xlsx) is loaded - fresh from the file, through the M3
boundary - into a throwaway in-memory SQLite database, and the table assistant asks it questions in
SQL. "Total Beacon sales in the North region" is then an exact SUM over real cells.

Safety: only ONE read-only SELECT (or WITH ... SELECT) runs; the connection is query-only, an
authorizer refuses everything except reading, and a step limit stops runaway queries. The database
lives in memory and disappears afterwards: the file is never changed.

describe() also reports what a careful person would notice: blank rows that were left out, empty
or duplicate column names, and columns whose NAME does not fit their CONTENT (e.g. a column called
"date" holding amounts) - the mislabelled column in the scenario.
"""

import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

from assistant.knowledge.parsers import ParseProblem, parse
from assistant.services.errors import InvalidInput, NotFound

MAX_ROWS_RETURNED = 60
MAX_STEPS = 5_000_000
TABLE_KINDS = ("csv", "tsv", "xlsx")
_NUMBER = re.compile(r"^[-+]?(?:[₹$€£]|rs\.?|inr)?\s?[-+]?\d[\d,]*(?:\.\d+)?\s?%?$", re.IGNORECASE)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}|^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$")
HINTS = {
    "date": ("date", "day", "month", "when", "deadline", "due"),
    "number": ("amount", "price", "cost", "revenue", "sales", "total", "qty", "quantity", "units", "count",
               "budget", "spend", "value", "score", "rate", "percent", "inr", "usd"),
    "text": ("name", "region", "city", "owner", "product", "status", "category", "description", "notes", "email"),
}


def column_name(header: str, taken: set) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(header).strip().lower()).strip("_") or "column"
    if name[0].isdigit():
        name = f"c_{name}"
    base, n = name, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def to_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text or not _NUMBER.match(text):
        return None
    cleaned = re.sub(r"(?i)[₹$€£,%\s]|rs\.?|inr", "", text)
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return int(number) if number.is_integer() and "." not in cleaned else number


def cell_type(value) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return "blank"
    if isinstance(value, (datetime, date)):
        return "date"
    if to_number(value) is not None:
        return "number"
    if isinstance(value, str) and _DATE.match(value.strip()):
        return "date"
    return "text"


def _sql_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    number = to_number(value)
    return number if number is not None else str(value).strip()


class TableEngine:
    def __init__(self, knowledge_service):
        self.ks = knowledge_service

    def tables_in_reach(self, workspaces: list[str]) -> list[dict]:
        docs = [d for d in self.ks.store.documents(workspaces=workspaces, status="indexed") if d["kind"] in TABLE_KINDS]
        return [{"document_id": d["id"], "workspace": d["workspace"], "path": d["path"], "kind": d["kind"]}
                for d in docs]

    def _document(self, path: str, workspaces: list[str]) -> dict:
        wanted = path.strip().replace("\\", "/").lower()
        docs = self.tables_in_reach(workspaces)
        exact = [d for d in docs if d["path"].lower() == wanted]
        ends = [d for d in docs if d["path"].lower().endswith("/" + wanted) or Path(d["path"]).name.lower() == wanted]
        found = exact or ends
        if not found:
            raise NotFound(f"no table {path!r} in the documents this assistant may reach (list_tables shows them)")
        if len(found) > 1:
            raise InvalidInput(f"{path!r} matches several tables: {', '.join(d['path'] for d in found)}; "
                               "give the full path")
        return found[0]

    def load(self, path: str, workspaces: list[str], sheet: str | None = None):
        doc = self._document(path, workspaces)
        target = self.ks.services.boundary.resolve(doc["workspace"], doc["path"])
        try:
            parsed = parse(target, target.read_bytes())
        except ParseProblem as problem:
            raise InvalidInput(f"{doc['path']} cannot be read now: {problem.reason}") from None
        tables = parsed.tables
        if not tables:
            raise InvalidInput(f"{doc['path']} has no table")
        if sheet:
            chosen = [t for t in tables if t.name.lower() == sheet.strip().lower()]
            if not chosen:
                raise NotFound(f"no sheet {sheet!r} in {doc['path']}; sheets: {', '.join(t.name for t in tables)}")
            return doc, chosen[0], tables
        return doc, tables[0], tables

    def describe(self, path: str, workspaces: list[str], sheet: str | None = None) -> dict:
        doc, table, tables = self.load(path, workspaces, sheet)
        taken: set = set()
        columns, warnings = [], []
        for index, header in enumerate(table.header):
            values = [row[index] for row in table.rows]
            kinds = [cell_type(v) for v in values]
            filled = [k for k in kinds if k != "blank"]
            main = max(set(filled), key=filled.count) if filled else "blank"
            sql = column_name(header, taken)
            columns.append({"name": header, "sql_name": sql, "type": main, "blank_cells": kinds.count("blank"),
                            "examples": [str(v) for v in values if str(v).strip()][:3]})
            if header.startswith("column_"):
                warnings.append(f"column {index + 1} has no name (called {header})")
            lowered = header.lower()
            for expected, words in HINTS.items():
                if filled and any(w in re.split(r"[^a-z]+", lowered) for w in words) and main != expected \
                        and not (expected == "date" and main == "text"):
                    warnings.append(f"column '{header}' sounds like a {expected} column but holds mostly "
                                    f"{main} values (e.g. {', '.join(columns[-1]['examples'])}): mislabelled?")
                    break
        if table.blank_rows:
            warnings.append(f"{table.blank_rows} blank row(s) were left out")
        return {"path": doc["path"], "sheet": table.name, "sheets": [t.name for t in tables], "rows": len(table.rows),
                "columns": columns, "warnings": warnings, "sql_table": "data",
                "sample": [dict(zip(table.header, [str(c) for c in row])) for row in table.rows[:5]]}

    def query(self, path: str, sql: str, workspaces: list[str], sheet: str | None = None) -> dict:
        statement = (sql or "").strip().rstrip(";").strip()
        lowered = statement.lower()
        if not (lowered.startswith("select") or lowered.startswith("with")):
            raise InvalidInput("only a SELECT query is allowed")
        if ";" in statement:
            raise InvalidInput("one query at a time")
        doc, table, _ = self.load(path, workspaces, sheet)
        taken: set = set()
        names = [column_name(h, taken) for h in table.header]
        connection = sqlite3.connect(":memory:")
        try:
            quoted = ", ".join('"' + n + '"' for n in names)       # quoted: a column may be called "order"
            connection.execute(f"CREATE TABLE data ({quoted})")
            connection.executemany(f"INSERT INTO data VALUES ({', '.join('?' for _ in names)})",
                                   [[_sql_value(v) for v in row] for row in table.rows])
            connection.execute("PRAGMA query_only = ON")

            def authorizer(action, arg1, arg2, db_name, trigger):
                allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
                return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

            connection.set_authorizer(authorizer)
            steps = {"n": 0}

            def progress():
                steps["n"] += 1000
                return 1 if steps["n"] > MAX_STEPS else 0

            connection.set_progress_handler(progress, 1000)
            try:
                cursor = connection.execute(statement)
            except sqlite3.Error as exc:
                raise InvalidInput(f"the query failed: {exc}. Columns: {', '.join(names)} (table name: data)") from None
            header = [d[0] for d in cursor.description or []]
            rows = cursor.fetchmany(MAX_ROWS_RETURNED + 1)
        finally:
            connection.close()
        return {"path": doc["path"], "sheet": table.name, "sql": statement, "columns": header,
                "rows": [list(r) for r in rows[:MAX_ROWS_RETURNED]], "more_rows": len(rows) > MAX_ROWS_RETURNED,
                "row_count_in_table": len(table.rows)}
