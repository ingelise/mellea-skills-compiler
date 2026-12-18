"""skillrt: a small runtime for compiled skills, with Mellea-compatible call shapes.

Import paths mirror the subset of Mellea that compiled skills use::

    from skillrt import start_session, generative
    from skillrt.backends.model_options import ModelOption
    from skillrt.stdlib.sampling import RepairTemplateStrategy
    from skillrt.stdlib.requirements import req, check, simple_validate
"""

from skillrt.generative import generative
from skillrt.session import Session, start_session

__version__ = "0.1.0"
__all__ = ["Session", "generative", "start_session", "__version__"]
