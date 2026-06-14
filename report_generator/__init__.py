# ---------------------------------------------------------------------------
# report_generator — on-demand reporting for the Trade Assistant
#
# Reads from SQLite only (no IBKR, no live bot) and produces:
#   - Per-trade HTML diaries with annotated Plotly charts   (diary.py)
#   - A portfolio summary snapshot                          (portfolio.py)
#   - An annual tax-export CSV                              (tax.py)
#
# Two data sources are supported behind one normalized Trade type (loader.py):
#   --source live → risk_positions in risk.db   (the live bot)
#   --source sim  → wf_positions  in wf_sim.db   (walk-forward simulation)
#
# CLI entry point is __main__.py:
#   python -m report_generator trade <TICKER> <ENTRY_DATE> [--source sim|live] [--run-id ID]
#   python -m report_generator summary [--source sim|live] [--run-id ID]
#   python -m report_generator tax <YEAR> [--source sim|live] [--run-id ID]
# ---------------------------------------------------------------------------
