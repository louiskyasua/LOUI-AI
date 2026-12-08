# LOUI-AI

**LOUI** is a Windows-focused hybrid online/offline AI assistant project.

The application source currently lives in the `LOUI/` directory.

## Repository layout

- `LOUI/app/core/` — configuration, connectivity, events, logging, paths, resources and assistant state.
- `LOUI/app/integrations/` — online OpenAI and local Ollama integrations.
- `LOUI/app/security/` — permission checks, audit logging, secret handling and redaction.
- `LOUI/app/intelligence/` — shared assistant and provider types.
- `LOUI/config/` — default application and model configuration.
- `LOUI/tests/` — automated tests.

## Requirements

- Python 3.13 or newer
- Windows x64 is the primary target

## Development

From the repository root, enter the project directory:

```powershell
cd LOUI
```

Create and activate a virtual environment, then install the declared dependencies:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Run the test suite:

```powershell
python -m pytest
```

Some integrations require their own local services or credentials. Keep real credentials in a local `.env` file; never commit that file.
