"""
bootstrap — Console-first startup orchestration for ATTICUS.

Replaces the Tk boot overlay with a native console bootstrap phase.
The main Tk UI is held withdrawn until the bootstrap controller
signals readiness and the operator dismisses the console gate.
"""
