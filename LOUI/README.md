# LOUI

**Pronunciation:** “Louie”.

LOUI is a Windows-focused hybrid online/offline AI assistant. It currently includes the provider-routing engine, OpenAI and Ollama integrations, security utilities, runtime composition, and a native desktop chat interface.

## Current modules

- **Core:** configuration, connectivity monitoring, event bus, logging, project paths, resource monitoring and assistant state.
- **Integrations:** OpenAI Responses API client and local Ollama client.
- **Intelligence:** normalized provider types and online/offline routing with safe fallback.
- **Runtime:** one factory that wires configuration, secrets, providers, connectivity and the assistant engine.
- **Desktop UI:** PySide6 chat window with streamed replies and online/offline status.
- **Security:** permission guard, audit logger, secret manager and sensitive-data redaction.
- **Tests:** core, security, provider, engine and runtime tests.

## Run the desktop app

From the `LOUI` directory, with the project dependencies installed:

```powershell
python -m app.main
```

Configure an OpenAI API key in the local `.env` file as `OPENAI_API_KEY=...`, or configure and run Ollama for local responses. Never commit your `.env` file.

## Current limitations

The chat interface streams provider text, but conversation history is currently held in memory only. Model tool calls are displayed as requests and are not executed. Voice, vision, desktop automation and persistent memory workflows are not yet connected to the chat interface.

See the repository-root README for environment setup and test commands.
