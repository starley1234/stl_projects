"""Ontology of reusable parametric part nodes (curator LLM builds it, weak models consume it)."""
from ai_gel.ontology.models import PartNode, ParamDef, resolve_parameters, node_card
from ai_gel.ontology.store import OntologyStore

__all__ = ["PartNode", "ParamDef", "resolve_parameters", "node_card", "OntologyStore"]
