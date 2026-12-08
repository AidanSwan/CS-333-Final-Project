class TallyError(Exception):
    """Base class for every error the CLI turns into an ``error: ...`` message."""


class ParseError(TallyError):
    """A bank CSV file (or a value in it) could not be understood."""


class DuplicateRuleError(TallyError):
    """A categorization rule with the same keyword already exists."""
