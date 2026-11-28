"""Pure stdlib data structures for versioned rule validation reports."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationIssue:
    """Single actionable validation error tied to a concrete file and JSON path."""

    file_path: str
    json_path: str
    code: str
    message: str

    def format_line(self) -> str:
        location = f"{self.file_path} ({self.json_path})" if self.json_path else self.file_path
        return f"[{self.code}] {location}: {self.message}"


@dataclass(frozen=True)
class ValidationReport:
    """Aggregated outcome of validating production rules and optional synthetic fixtures."""

    checked_files: tuple[str, ...]
    issues: tuple[ValidationIssue, ...]

    @property
    def ok(self) -> bool:
        return len(self.issues) == 0

    def format_text(self) -> str:
        if self.ok:
            return (
                f"OK: validated {len(self.checked_files)} file(s) with 0 errors.\n"
                + "\n".join(f"  - {path}" for path in self.checked_files)
            )
        lines = [
            f"FAILED: {len(self.issues)} error(s) across {len(self.checked_files)} checked file(s):"
        ]
        lines.extend(f"  - {issue.format_line()}" for issue in self.issues)
        return "\n".join(lines)
