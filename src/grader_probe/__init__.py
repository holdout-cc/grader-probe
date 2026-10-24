"""grader-probe: test reward functions and answer checkers before you train on them."""

__version__ = "0.1.0"

from .adapters import make_trl_adapter, pair_adapter  # noqa: E402
from .answers import analyse, classify, parse_number  # noqa: E402
from .cases import Case, CaseError, CaseWarning, load_cases  # noqa: E402
from .checks import (  # noqa: E402
    FULL_CREDIT,
    NO_CREDIT,
    Check,
    CheckContext,
    all_checks,
    get_check,
    register_check,
    unregister_check,
)
from .formats import AnswerFormat, parse_format  # noqa: E402
from .loader import load_object  # noqa: E402
from .report import Report  # noqa: E402
from .runner import Probe, ProbeResult, coerce_score, generate_probes, probe  # noqa: E402

__all__ = [
    "__version__",
    "AnswerFormat",
    "Case",
    "CaseError",
    "CaseWarning",
    "Check",
    "CheckContext",
    "FULL_CREDIT",
    "NO_CREDIT",
    "Probe",
    "ProbeResult",
    "Report",
    "all_checks",
    "analyse",
    "classify",
    "coerce_score",
    "generate_probes",
    "get_check",
    "load_cases",
    "load_object",
    "make_trl_adapter",
    "pair_adapter",
    "parse_format",
    "parse_number",
    "probe",
    "register_check",
    "unregister_check",
]
