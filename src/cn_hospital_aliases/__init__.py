"""Filing-anchored Chinese hospital alias resolution.

Zero runtime dependencies. Shared by the Python library, CLI, Web service,
and WorkBuddy skill.
"""

from .batch import resolve_bytes, resolve_file, resolve_table
from .normalize import normalize, normalize_city, province_code
from .registry import Alias, Evidence, Filing, Institution, Registry, RelatedInstitution
from .resolve import Candidate, MatchedAlias, ResolveResult

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "Alias",
    "Candidate",
    "Evidence",
    "Filing",
    "Institution",
    "MatchedAlias",
    "Registry",
    "RelatedInstitution",
    "ResolveResult",
    "normalize",
    "normalize_city",
    "province_code",
    "resolve_bytes",
    "resolve_file",
    "resolve_table",
]
