# LOUI

**Pronunciation:** “Louie”.

LOUI is a Windows-focused hybrid online/offline AI assistant. The repository contains an initial implementation of its core infrastructure, provider integrations, security utilities, configuration and tests.

## Current modules

- **Core:** configuration loading, connectivity monitoring, event bus, logging, project paths, resource monitoring and assistant state.
- **Integrations:** OpenAI API client and local Ollama client.
- **Intelligence:** shared types for assistant/provider interactions.
- **Security:** permission guard, audit logger, secret manager and sensitive-data redaction.
- **Configuration:** application defaults and model definitions.
- **Tests:** core and security behavior.

## Development status

This is an actively developed project. Not every planned capability (including the complete desktop interface, voice, vision, automation and persistent memory workflows) is implemented yet.

See the repository-root README for setup and test commands.
