"""Portable, offline modules adapted from the team's PromptGate v2.5 submission.

The source modules came from gateway/{rules,ctxfmt,translate,translate_data}.py.
Only message manipulation, context display and glossary lookup are included.
The dictionary is for reading assistance and must not be used as a grader.
No desktop UI, network listener, upstream connection or persistent store is used.
"""

from .ctxfmt import classify_messages
from .rules import apply_rules
from .translate import translate_text

__all__ = ["apply_rules", "classify_messages", "translate_text"]
