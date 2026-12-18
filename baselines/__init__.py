"""Baseline methods compared with COVER: LLM2SQL, Self-Debugging, DIN-SQL and EHRAgent."""
from .din_sql import DinSQL
from .ehragent import EHRAgent
from .llm2sql import LLM2SQL
from .self_debugging import SelfDebugging

BASELINES = {c.method: c for c in (LLM2SQL, SelfDebugging, DinSQL, EHRAgent)}
