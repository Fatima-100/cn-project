"""Check a student's password against data/students.csv (Fix 2)."""

from __future__ import annotations

import csv
import hmac


def load_students(path: str) -> dict[str, str]:
    with open(path, newline="", encoding="utf-8") as f:
        return {row["student_id"]: row["credential"] for row in csv.DictReader(f)}


def credential_ok(
    students: dict[str, str] | None,
    student_id: str,
    credential: object,
) -> bool:
    if students is None:  # auth switched off (unit tests, load experiments)
        return True
    expected = students.get(student_id)
    if expected is None:
        return False
    given = str(credential or "").encode("utf-8", "replace")
    return hmac.compare_digest(expected.encode("utf-8"), given)
