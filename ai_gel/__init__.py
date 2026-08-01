"""AI-Driven Generative Engineering Lab (AI-GEL).

Importing the package bootstraps environment unification (.env + variable
aliases) so every submodule sees a consistent process environment.
"""
from . import _env  # noqa: F401  (side-effect: load .env, set legacy aliases)

__version__ = "0.5.0"
