# ADR 0001: One modular Python package

Status: accepted

Wardline uses one `wardline` package split into core contracts, use cases, adapters and entry points. Imports point inward: core imports no project modules, use cases depend on core, adapters implement ports, and bootstrap code wires concrete classes. This keeps llama.cpp, SQLite and LuminusRAG replaceable without coupling domain behavior to infrastructure.
