# Project documentation

## Overview

LinguaDocs is a Python-backed application with separate `backend/` and `frontend/` directories, a root `main.py`, and an assets directory. The project appears designed for language/document workflows; confirm feature-level behavior in the implementation before integrating it.

## Development

Create a Python virtual environment, install `requirements.txt`, and inspect `main.py` for the backend startup command. Install frontend dependencies from the frontend manifest if present, then run the two components using their local development commands.

## Data and privacy

Treat uploaded documents and language content as potentially sensitive. Validate file types, use bounded upload sizes, avoid logging document contents, and define retention and deletion behavior.
