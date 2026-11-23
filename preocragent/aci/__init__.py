"""OCR-ACI: tools and guardrails shared by agent-base, OpenHands and smolagents.

`client` (the four LLM-facing tools) imports only the standard library and is
the only module an agent sandbox needs. `session`, `server` and `montage` run
in the project environment and are not imported here, so that importing this
package stays dependency-free.
"""
