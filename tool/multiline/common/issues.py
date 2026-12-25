"""Collection of input problems.

Readers and checks never stop at the first problem: they add an Issue and go on, so
that the user gets every problem of a peril in one run.
"""

from dataclasses import dataclass, field

ERROR = "ERROR"
WARNING = "WARNING"


@dataclass(frozen=True)
class Issue:
    """One problem found in the inputs or during the run."""
    severity: str          # ERROR (blocks the peril) or WARNING (information, run continues)
    code: str              # stable check identifier, e.g. "CHK-FEASIBILITY"
    message: str           # what is wrong
    file: str = ""         # file concerned (name only)
    location: str = ""     # row / column / LoB / parameter concerned
    hint: str = ""         # how to fix it

    def describe(self):
        where = " - ".join(part for part in (self.file, self.location) if part)
        text = f"[{self.code}] {self.message}"
        if where:
            text = f"{where}: {text}"
        if self.hint:
            text = f"{text} -> {self.hint}"
        return text


@dataclass
class IssueLog:
    """Problems of one peril (or of the run), in the order they were found."""
    issues: list = field(default_factory=list)

    def error(self, code, message, file="", location="", hint=""):
        self.issues.append(Issue(ERROR, code, message, file, location, hint))

    def warning(self, code, message, file="", location="", hint=""):
        self.issues.append(Issue(WARNING, code, message, file, location, hint))

    def extend(self, other):
        self.issues.extend(other.issues)

    @property
    def errors(self):
        return [issue for issue in self.issues if issue.severity == ERROR]

    @property
    def warnings(self):
        return [issue for issue in self.issues if issue.severity == WARNING]

    @property
    def has_errors(self):
        return any(issue.severity == ERROR for issue in self.issues)

    def codes(self, severity=None):
        """Set of the check codes raised (optionally for one severity), handy in tests."""
        return {issue.code for issue in self.issues if severity is None or issue.severity == severity}
