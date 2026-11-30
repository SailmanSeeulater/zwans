"""hirelane: a small applicant tracking system."""

from hirelane.errors import HirelaneError, NotFound
from hirelane.hirelane import Hirelane

__version__ = "2.4.0"

__all__ = ["Hirelane", "HirelaneError", "NotFound", "__version__"]
