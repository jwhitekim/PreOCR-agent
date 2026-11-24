"""AgenticIR (Zhu et al., ICLR 2025) re-implemented from the paper only.

The public AgenticIR code has no licence and is not used, read or imported
(2026-11-22 user decision). Every value below cites the paper (arXiv
2410.17809v2) or is marked "not in paper, implementation choice"; the full
mapping is _workspace/W4_agenticir_table.md.

    tools.py     single-degradation toolbox (paper Tab. 9, subset with weights)
    models.py    VLM (DepictQA role) and LLM (GPT-4 role) clients, Tab. 7 prompts
    workflow.py  Algorithms 1-2, subtask execution, reflection, PickBest

This is a minimal re-implementation for the train applicability check; the
VLM/LLM in use are local stand-ins, not the paper's models.
"""
